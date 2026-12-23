# Your first contribution

A developer combines two hooks for one request. On the next request, they use only the first hook. Why does the server still see both?

This bug was fixed in Niquests 3.21.6. Follow the [original patch](https://github.com/jawah/niquests/commit/d59c5b2cedfacf9db5f32a29b55d5d6f7ee2e59a) or run the test in [your checkout](../contributing.md#code-contributions). The fix is already on `main`.

## Start with the second request

Open [`test_combined_lifecycle_hooks`](https://github.com/jawah/niquests/blob/main/tests/test_hooks.py) in `tests/test_hooks.py`. The first hook sets the `X-Order` header. The second hook appends `, second`. A local HTTPBin server echoes the headers it received.

| Request | Hooks supplied | Before the fix | After the fix |
| --- | --- | --- | --- |
| `POST /post` | `first + Second()` | `first, second` | `first, second` |
| `GET /headers` | `first` | `first, second` | `first` |

The POST succeeds in both versions. A test that stops there misses the regression. Reusing the **same instance** of `first` on the GET exposes the change.

## Reproduce the failure

To see the failure yourself, create a separate Git worktree from the parent of the fix. Bring over **only the regression test file** from the fixing commit. This leaves your working branch alone. Run these commands from a full clone with Nox available.

```sh
git worktree add --detach ../niquests-hooks-demo 36db07f4
cd ../niquests-hooks-demo
git restore --source=d59c5b2c -- tests/test_hooks.py
nox -s test-3.12 -- tests/test_hooks.py::test_combined_lifecycle_hooks
```

The failure points to the echoed header on the second request.

```console
>       assert original.json()["headers"]["X-Order"] == "first"
E       AssertionError: assert 'first, second' == 'first'
```

## Trace the shared list

Look at `_BaseLifeCycleHook.__add__` in [`src/niquests/hooks.py`](https://github.com/jawah/niquests/blob/d59c5b2c/src/niquests/hooks.py). Assigning a list to another dictionary leaves both dictionaries pointing at that list. Applying `+=` then extends the original.

```diff
-        tmp_store = {}
         combined_hooks: _BaseLifeCycleHook[_HV] = _BaseLifeCycleHook()
-
-        for h, fns in self._store.items():
-            tmp_store[h] = fns
-            tmp_store[h] += other._store[h]
-
-        combined_hooks._store = tmp_store
+        combined_hooks._store = {event: fns + other._store[event] for event, fns in self._store.items()}
         return combined_hooks
```

Adding two lists with `+` creates a fresh list for each event. The callbacks retain their order and the original hook keeps its own list.

## Verify the change

Still in the disposable worktree, bring in the fixed file and repeat the test. Then run its neighbors.

```sh
git restore --source=d59c5b2c -- src/niquests/hooks.py
nox -r -s test-3.12 -- tests/test_hooks.py::test_combined_lifecycle_hooks
nox -r -s test-3.12 -- tests/test_hooks.py
```

The focused test should now pass. To clean up, first confirm the demo contains only the two files you brought over. If you made any edits you want to keep, save them before restoring those files.

```sh
git status --short
```

From the demo worktree, restore its two files and return to the original clone. Adjust `../niquests` if your clone has a different name.

```sh
git restore -- tests/test_hooks.py src/niquests/hooks.py
cd ../niquests
git worktree remove ../niquests-hooks-demo
```

For your own fix, keep the regression test and implementation together in the [pull request](pull-requests.md). Describe the second request, the actual header and the value a caller should expect.
