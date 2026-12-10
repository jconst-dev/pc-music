# Security policy

## Supported versions

| Version | Supported |
|---|---|
| 1.0.x | Yes |
| < 1.0 | No |

## Security model

Hardware Pulse is a single-user desktop application.

- **Local access only.**
  - The HTTP server binds to `127.0.0.1` by default.
  - Every request is rejected unless the client address is loopback and the `Host` header names a local host. This blocks remote access and DNS-rebinding attempts.
- **No authentication.** Any process running on the same machine, under any user, can reach the API. Don't run Hardware Pulse on shared machines where you distrust other local users.
- **Bounded input.**
  - Request bodies are capped at 1 MiB, enforced both on the declared length and while the body streams, and Studio routes are capped at 64 KiB.
  - Names, list sizes, and numeric parameters are validated.
- **File access.**
  - Recordings and exports are written only inside the configured recordings directory, and the paths are validated.
  - Preferences and the Studio library are written atomically; corrupt files are set aside instead of being overwritten.
- **No outbound traffic.** The application makes no network requests and sends no telemetry. FastAPI's OpenTelemetry hooks are disabled.
- **Hardware data stays local.** Telemetry consists of aggregate counters only: no packet capture, file contents, or process command lines.
  - On Windows, one fixed PowerShell command (`Get-CimInstance Win32_PhysicalMemory`) reads the memory-module inventory.
  - The opt-in Linux `perf` collector measures only its own thread.

## Reporting a vulnerability

Please don't open a public issue for security problems. Use GitHub's private vulnerability reporting on the repository's **Security** tab. If that isn't available, contact the maintainer through their GitHub profile ([jconst-dev](https://github.com/jconst-dev)) and ask for a private channel.

Please include:
- the affected version or commit;
- your operating system;
- the steps to reproduce;
- the impact you observed.

You should get an acknowledgement within 7 days. Please allow a reasonable time for a fix before disclosing the problem publicly.
