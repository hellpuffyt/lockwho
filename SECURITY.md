# Security

## Reporting a problem

Use GitHub's private vulnerability reporting: the **Security** tab of this repository, then **Report a
vulnerability**. Please do not open a public issue for it. Only the latest version gets fixes.

What counts: any way in which running lockwho changes a database, takes or drops another process's lock,
stops a process, or lets a file name or command line control your terminal.

## What to know

- It reads the first 100 bytes of the database file and asks the kernel about locks. It sends nothing
  over the network.
- It prints the command lines of other processes. These can contain passwords or private paths. Look
  before you share the output.
- Do not import it into a process that has the database open. See [docs/limits.md](docs/limits.md).
