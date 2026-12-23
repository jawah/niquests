# Niquests for coding agents

Give Codex, Claude Code or OpenCode the Niquests skill. It helps your agent reuse connections, choose between `asyncio.gather()` and `Session.gather()`, bound concurrent work and keep credentials scoped to the right requests. The [migration guide](dev/migrate.md) includes a ready-to-copy prompt for HTTPX, aiohttp and Requests.

## Install in your project { #install-from-a-download }

Choose your agent and operating system. Run the command from your project root. On Windows, use PowerShell.

<div id="skill-install" markdown="1">

The commands use the Codex folder. For another agent, replace `.agents/skills` with its folder.

- **Codex** `.agents/skills`
- **Claude Code** `.claude/skills`
- **OpenCode** `.opencode/skills`

=== "macOS"

    ```sh
    mkdir -p .agents/skills && curl -fsSL {{site_url}}niquests-skill.tar.gz | tar -xzk -C .agents/skills
    ```

=== "Linux"

    ```sh
    mkdir -p .agents/skills && curl -fsSL {{site_url}}niquests-skill.tar.gz | tar -xzk -C .agents/skills
    ```

=== "Windows"

    ```powershell
    $zip = "$env:TEMP\niquests-skill.zip"; Invoke-RestMethod {{site_url}}niquests-skill.zip -OutFile $zip -ErrorAction Stop; Expand-Archive $zip .agents/skills
    ```

[Download ZIP](niquests-skill.zip){ .skill-download download }

</div>

To install manually, extract the ZIP into your agent’s `skills` folder. Review `niquests/SKILL.md` and `niquests/references/` before use.

## Try a task

Choose a prompt and run it in a project that contains the client you want to improve.

=== "Multiplexing"

    > Use the Niquests skill to check whether multiplexed=True would help this client. Identify independent requests and measure time to the first useful result on a local HTTP/2 server. Check HTTP/1.1 fallback too.

=== "Async"

    > Use the Niquests skill to review this async client. Bound the work in flight, reuse its session and close streamed responses on cancellation. Test it against a local app.

=== "Security"

    > Use the Niquests skill to review credentials, cookies, TLS and redirects. Decide which requests can safely share a session. Preserve certificate checks. Test locally with two synthetic users and verify that neither user's login state reaches the other's requests.

=== "Migrate"

    > Use the Niquests skill to port this async client from HTTPX or aiohttp to AsyncSession. Compare both clients against the same local server. Check repeated query fields, redirects, timeouts, JSON media types and streamed text.

## Install from the repository

You can also run the [Skills CLI](https://skills.sh/docs/cli) from your project directory and choose your client.

```sh
npx skills add jawah/niquests --skill niquests
```

For an unpublished checkout, substitute the path to your local Niquests repository for `jawah/niquests`.

## Read the documentation as text

[Page index](llms.txt) · [Full manual](llms-full.txt) · [JSON API references](api.json)
