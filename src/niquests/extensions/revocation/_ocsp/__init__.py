from __future__ import annotations

import contextlib
import ssl
import threading
import typing
import warnings
from collections import deque
from functools import lru_cache
from hashlib import sha256
from random import randint
from time import monotonic, time

from qh3._hazmat import (
    Certificate,
    CryptoError,
    OCSPCertStatus,
    OCSPRequest,
    OCSPResponse,
    OCSPResponseStatus,
    ReasonFlags,
)

from ....exceptions import RequestException, SSLError
from ....models import PreparedRequest
from ....packages.urllib3 import ConnectionInfo
from ....packages.urllib3.contrib.resolver import BaseResolver
from ....packages.urllib3.exceptions import SecurityWarning
from ....typing import ProxyType
from ....utils import is_private_ip


@lru_cache(maxsize=64)
def _parse_x509_der_cached(der: bytes) -> Certificate:
    return Certificate(der)


def _parse_issuer(content: bytes) -> Certificate | None:
    try:
        if b"-----BEGIN CERTIFICATE-----" in content:
            content = ssl.PEM_cert_to_DER_cert(content.decode())
        return Certificate(content)
    except (ValueError, CryptoError):
        return None


def _response_expired(next_update: int | None, url: str | None, protocol: str, strict: bool) -> bool:
    if next_update is None or next_update > time():
        return False

    if strict:
        warnings.warn(f"Unable to verify {url} via {protocol}. The response has expired.", SecurityWarning)
    return True


def _ocsp_cache_deadline(response: OCSPResponse, unknown_until: float) -> float:
    if response.certificate_status == OCSPCertStatus.REVOKED:
        return float("inf")

    deadline = response.next_update if response.next_update is not None else float("inf")
    if response.certificate_status == OCSPCertStatus.UNKNOWN:
        return min(deadline, unknown_until)
    return deadline


def _ocsp_eviction_key(store: dict[str, OCSPResponse], unknown_until: dict[str, float]) -> str:
    def priority(key: str) -> tuple[bool, float]:
        response = store[key]
        if response.response_status != OCSPResponseStatus.SUCCESSFUL:
            return False, 0
        # Keep revocations if we can evict an expired or expiring status instead.
        return response.certificate_status == OCSPCertStatus.REVOKED, _ocsp_cache_deadline(response, unknown_until.get(key, 0))

    return min(store, key=priority)


def _ocsp_mean_interval(timings: deque[float]) -> float:
    return (timings[-1] - timings[0]) / (len(timings) - 1) if len(timings) > 1 else 0.0


def _record_ocsp_lookup(timings: deque[float], hold_until: float) -> float:
    now = monotonic()
    if now < hold_until:
        return hold_until

    timings.append(now)
    if len(timings) == timings.maxlen and _ocsp_mean_interval(timings) <= 1.0:
        timings.clear()
        return now + 60
    return 0.0


@lru_cache(maxsize=64)
def _fingerprint_raw_data(payload: bytes) -> str:
    return "".join([format(i, "02x") for i in sha256(payload).digest()])


def _str_fingerprint_of(certificate: Certificate) -> str:
    return _fingerprint_raw_data(certificate.public_bytes())


def readable_revocation_reason(flag: ReasonFlags | None) -> str | None:
    return str(flag).split(".")[-1].lower() if flag is not None else None


class InMemoryRevocationStatus:
    def __init__(self, max_size: int = 2048):
        self._max_size: int = max_size
        self._store: dict[str, OCSPResponse] = {}
        self._issuers_map: dict[str, Certificate] = {}
        self._unknown_until: dict[str, float] = {}
        self._timings: deque[float] = deque(maxlen=10)
        self._failure_count: int = 0
        self._access_lock = threading.RLock()
        self._second_level_locks: dict[str, threading.RLock] = {}
        self._hold_until = 0.0

    @staticmethod
    def support_pickle() -> bool:
        """This gives you a hint on whether you can cache it to restore later."""
        return hasattr(OCSPResponse, "serialize")

    def __getstate__(self) -> dict[str, typing.Any]:
        with self._access_lock:
            return {
                "_max_size": self._max_size,
                "_store": {k: v.serialize() for k, v in self._store.items()},
                "_issuers_map": {k: v.serialize() for k, v in self._issuers_map.items()},
                "_failure_count": self._failure_count,
                "_unknown_until": self._unknown_until.copy(),
            }

    @contextlib.contextmanager
    def lock_for(self, peer_certificate: Certificate) -> typing.Generator[None]:
        fingerprint: str = _str_fingerprint_of(peer_certificate)

        with self._access_lock:
            if fingerprint not in self._second_level_locks:
                self._second_level_locks[fingerprint] = threading.RLock()

            lock = self._second_level_locks[fingerprint]

        lock.acquire()

        try:
            yield
        finally:
            lock.release()

    def __setstate__(self, state: dict[str, typing.Any]) -> None:
        if "_store" not in state or "_issuers_map" not in state or "_max_size" not in state:
            raise OSError("unrecoverable state for InMemoryRevocationStatus")

        self._access_lock = threading.RLock()
        self._second_level_locks = {}
        self._hold_until = 0.0
        self._timings = deque(maxlen=10)

        self._max_size = state["_max_size"]
        self._failure_count = state["_failure_count"] if "_failure_count" in state else 0

        self._unknown_until = state.get("_unknown_until", {})
        self._store = {}

        for k, v in state["_store"].items():
            self._store[k] = OCSPResponse.deserialize(v)

        self._issuers_map = {}

        for k, v in state["_issuers_map"].items():
            self._issuers_map[k] = Certificate.deserialize(v)

    def get_issuer_of(self, peer_certificate: Certificate) -> Certificate | None:
        with self._access_lock:
            fingerprint: str = _str_fingerprint_of(peer_certificate)

            if fingerprint not in self._issuers_map:
                return None

            return self._issuers_map[fingerprint]

    def __len__(self) -> int:
        with self._access_lock:
            return len(self._store)

    def incr_failure(self) -> None:
        with self._access_lock:
            self._failure_count += 1

    @property
    def failure_count(self) -> int:
        return self._failure_count

    def rate(self) -> float:
        with self._access_lock:
            return _ocsp_mean_interval(self._timings)

    @property
    def hold(self) -> bool:
        return monotonic() < self._hold_until

    def check(self, peer_certificate: Certificate) -> OCSPResponse | None:
        with self._access_lock:
            fingerprint: str = _str_fingerprint_of(peer_certificate)

            if fingerprint not in self._store:
                return None

            cached_response = self._store[fingerprint]

            # Old pickles have no receipt time, so refresh UNKNOWN on first use.
            if time() >= _ocsp_cache_deadline(cached_response, self._unknown_until.get(fingerprint, 0)):
                del self._store[fingerprint]
                self._unknown_until.pop(fingerprint, None)
                return None

            return cached_response

    def save(
        self,
        peer_certificate: Certificate,
        issuer_certificate: Certificate,
        ocsp_response: OCSPResponse,
    ) -> None:
        with self._access_lock:
            peer_fingerprint = _str_fingerprint_of(peer_certificate)
            if peer_fingerprint not in self._store and len(self._store) >= self._max_size:
                key = _ocsp_eviction_key(self._store, self._unknown_until)
                del self._store[key]
                del self._issuers_map[key]
                self._unknown_until.pop(key, None)

            self._store[peer_fingerprint] = ocsp_response
            if ocsp_response.certificate_status == OCSPCertStatus.UNKNOWN:
                self._unknown_until[peer_fingerprint] = time() + 3600
            else:
                self._unknown_until.pop(peer_fingerprint, None)
            self._issuers_map[peer_fingerprint] = issuer_certificate
            self._failure_count = 0

            self._hold_until = _record_ocsp_lookup(self._timings, self._hold_until)


def verify(
    r: PreparedRequest,
    strict: bool = False,
    timeout: float | int = 0.2,
    proxies: ProxyType | None = None,
    resolver: BaseResolver | None = None,
    happy_eyeballs: bool | int = False,
    cache: InMemoryRevocationStatus | None = None,
) -> None:
    conn_info: ConnectionInfo | None = r.conn_info

    # we can't do anything in that case.
    if conn_info is None or conn_info.certificate_der is None or conn_info.certificate_dict is None:
        return

    endpoints: list[str] = [  # type: ignore
        # exclude non-HTTP endpoint. like ldap.
        ep  # type: ignore
        for ep in list(conn_info.certificate_dict.get("OCSP", []))  # type: ignore
        if ep.startswith("http://")  # type: ignore
    ]

    # well... not all issued certificate have a OCSP entry. e.g. mkcert.
    if not endpoints:
        return

    if cache is None:
        cache = InMemoryRevocationStatus()

    # some corporate environment
    # have invalid OCSP implementation
    # they use a cert that IS NOT in the chain
    # to sign the response. It's weird but true.
    # see https://github.com/jawah/niquests/issues/274
    ignore_signature_without_strict = (
        bool(proxies) or conn_info.destination_address is not None and is_private_ip(conn_info.destination_address[0])
    )
    verify_signature = strict is True or ignore_signature_without_strict is False

    peer_certificate = _parse_x509_der_cached(conn_info.certificate_der)

    with cache.lock_for(peer_certificate):
        cached_response = cache.check(peer_certificate)

        if cached_response is not None:
            issuer_certificate = cache.get_issuer_of(peer_certificate)

            if issuer_certificate:
                conn_info.issuer_certificate_der = issuer_certificate.public_bytes()

            if cached_response.response_status == OCSPResponseStatus.SUCCESSFUL:
                if cached_response.certificate_status == OCSPCertStatus.REVOKED:
                    r.ocsp_verified = False
                    raise SSLError(
                        (
                            f"Unable to establish a secure connection to {r.url} because the certificate has been revoked "
                            f"by issuer ({readable_revocation_reason(cached_response.revocation_reason) or 'unspecified'}). "
                            "You should avoid trying to request anything from it as the remote has been compromised. ",
                            "See https://niquests.readthedocs.io/en/latest/user/advanced.html#ocsp-or-certificate-revocation "
                            "for more information.",
                        )
                    )
                elif cached_response.certificate_status == OCSPCertStatus.UNKNOWN:
                    r.ocsp_verified = False
                    if strict is True:
                        raise SSLError(
                            f"Unable to establish a secure connection to {r.url} because the issuer does not know "
                            "whether certificate is valid or not. This error occurred because you enabled strict mode "
                            "for the OCSP / Revocation check."
                        )
                else:
                    r.ocsp_verified = True

            return

        # Limit new downloads only after checking for a cached revocation.
        if not strict and (cache.failure_count >= 4 or cache.hold):
            return

        from ....sessions import Session

        with Session(resolver=resolver, happy_eyeballs=happy_eyeballs) as session:
            session.trust_env = False
            if proxies:
                session.proxies = proxies

            # When using Python native capabilities, you won't have the issuerCA DER by default.
            # Unfortunately! But no worries, we can circumvent it!
            # Three ways are valid to fetch it (in order of preference, safest to riskiest):
            #   - The issuer can be (but unlikely) a root CA.
            #   - Retrieve it by asking it from the TLS layer.
            #   - Downloading it using specified caIssuers from the peer certificate.
            if conn_info.issuer_certificate_der is None:
                # It could be a root (self-signed) certificate. Or a previously seen issuer.
                issuer_certificate = cache.get_issuer_of(peer_certificate)

                hint_ca_issuers: list[str] = [
                    ep  # type: ignore
                    for ep in list(conn_info.certificate_dict.get("caIssuers", []))  # type: ignore
                    if ep.startswith("http://")  # type: ignore
                ]

                # try to do AIA fetching of intermediate certificate (issuer)
                if issuer_certificate is None and hint_ca_issuers:
                    try:
                        raw_intermediary_response = session.get(hint_ca_issuers[0])
                    except RequestException:
                        pass
                    else:
                        if raw_intermediary_response.status_code and 300 > raw_intermediary_response.status_code >= 200:
                            raw_intermediary_content = raw_intermediary_response.content

                            if raw_intermediary_content is not None:
                                issuer_certificate = _parse_issuer(raw_intermediary_content)

                # Well! We're out of luck. No further should we go.
                if issuer_certificate is None:
                    # aia fetching should be counted as general ocsp failure too.
                    cache.incr_failure()
                    if strict:
                        warnings.warn(
                            (
                                f"Unable to insure that the remote peer ({r.url}) has a currently valid certificate "
                                "via OCSP. You are seeing this warning due to enabling strict mode for OCSP / "
                                "Revocation check. Reason: Remote did not provide any intermediary certificate."
                            ),
                            SecurityWarning,
                        )
                    return
            else:
                issuer_certificate = Certificate(conn_info.issuer_certificate_der)

            try:
                req = OCSPRequest(peer_certificate.public_bytes(), issuer_certificate.public_bytes())
            except ValueError:
                if strict:
                    warnings.warn(
                        (
                            f"Unable to insure that the remote peer ({r.url}) has a currently valid certificate via OCSP. "
                            "You are seeing this warning due to enabling strict mode for OCSP / Revocation check. "
                            "Reason: The X509 OCSP generator failed to assemble the request."
                        ),
                        SecurityWarning,
                    )
                return

            if conn_info.issuer_certificate_der is None:
                conn_info.issuer_certificate_der = issuer_certificate.public_bytes()

            try:
                ocsp_http_response = session.post(
                    endpoints[randint(0, len(endpoints) - 1)],
                    data=req.public_bytes(),
                    headers={"Content-Type": "application/ocsp-request"},
                    timeout=timeout,
                )
            except RequestException as e:
                # we want to monitor failures related to the responder.
                # we don't want to ruin the http experience in normal circumstances.
                cache.incr_failure()
                if strict:
                    warnings.warn(
                        (
                            f"Unable to insure that the remote peer ({r.url}) has a currently valid certificate via OCSP. "
                            "You are seeing this warning due to enabling strict mode for OCSP / Revocation check. "
                            f"Reason: {e}"
                        ),
                        SecurityWarning,
                    )
                return

            if ocsp_http_response.status_code and 300 > ocsp_http_response.status_code >= 200:
                if ocsp_http_response.content is None:
                    return  # Defensive: an empty HTTP success has a bytes body, even for 204.

                try:
                    ocsp_resp = OCSPResponse(ocsp_http_response.content)
                except (ValueError, CryptoError):
                    if strict:
                        warnings.warn(
                            (
                                f"Unable to insure that the remote peer ({r.url}) has a currently valid certificate via OCSP. "
                                "You are seeing this warning due to enabling strict mode for OCSP / Revocation check. "
                                "Reason: The X509 OCSP parser failed to read the response"
                            ),
                            SecurityWarning,
                        )
                    return

                # Verify the signature of the OCSP response with issuer public key
                if verify_signature:
                    try:
                        if not ocsp_resp.authenticate_for(issuer_certificate.public_bytes()):  # type: ignore[attr-defined]
                            raise SSLError(
                                f"Unable to establish a secure connection to {r.url} "
                                "because the OCSP response received has been tampered. "
                                "You could be targeted by a MITM attack."
                            )
                    except (ValueError, CryptoError):
                        if strict:
                            warnings.warn(f"Unable to verify the response signature via OCSP for {r.url}.", SecurityWarning)
                        return

                if _response_expired(ocsp_resp.next_update, r.url, "OCSP", strict):
                    return

                cache.save(peer_certificate, issuer_certificate, ocsp_resp)

                if ocsp_resp.response_status == OCSPResponseStatus.SUCCESSFUL:
                    if ocsp_resp.certificate_status == OCSPCertStatus.REVOKED:
                        r.ocsp_verified = False
                        raise SSLError(
                            f"Unable to establish a secure connection to {r.url} because the certificate has been revoked "
                            f"by issuer ({readable_revocation_reason(ocsp_resp.revocation_reason) or 'unspecified'}). "
                            "You should avoid trying to request anything from it as the remote has been compromised. "
                            "See https://niquests.readthedocs.io/en/latest/user/advanced.html#ocsp-or-certificate-revocation "
                            "for more information."
                        )
                    if ocsp_resp.certificate_status == OCSPCertStatus.UNKNOWN:
                        r.ocsp_verified = False
                        if strict is True:
                            raise SSLError(
                                f"Unable to establish a secure connection to {r.url} because the issuer does not know whether "
                                "certificate is valid or not. This error occurred because you enabled strict mode for "
                                "the OCSP / Revocation check."
                            )
                    else:
                        r.ocsp_verified = True
                else:
                    if strict:
                        warnings.warn(
                            (
                                f"Unable to insure that the remote peer ({r.url}) has a currently valid certificate via OCSP. "
                                "You are seeing this warning due to enabling strict mode for OCSP / Revocation check. "
                                f"OCSP Server Status: {ocsp_resp.response_status}"
                            ),
                            SecurityWarning,
                        )
            else:
                if strict:
                    warnings.warn(
                        (
                            f"Unable to insure that the remote peer ({r.url}) has a currently valid certificate via OCSP. "
                            "You are seeing this warning due to enabling strict mode for OCSP / Revocation check. "
                            f"OCSP Server Status: {str(ocsp_http_response)}"
                        ),
                        SecurityWarning,
                    )


__all__ = ("verify",)
