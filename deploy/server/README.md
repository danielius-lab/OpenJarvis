# Jarvis on a server of his own

A codespace sleeps when nobody uses it. On a rented server Jarvis stays on day
and night, starts again by himself after a crash or a restart, and still
installs merged changes from `main`.

What you need: Ubuntu 24.04 with 8 GB of memory, a Groq key, and a free
[Tailscale](https://tailscale.com) account.

1. Sign in to the server as `root` and run:

   ```bash
   bash <(curl -fsSL https://raw.githubusercontent.com/danielius-lab/OpenJarvis/main/deploy/server/install.sh)
   ```

   It asks for the Groq key, and shows a link to sign in to Tailscale. If it
   shows a second link, about HTTPS, open that one too: without HTTPS the
   browser does not let Jarvis use the microphone.
2. Install Tailscale on your computer and sign in the same way. Open the
   address the installer printed.
3. On the [Tailscale machines page](https://login.tailscale.com/admin/machines),
   open the menu next to `jarvis` and choose **Disable key expiry**. Otherwise
   you have to sign him in again after about 180 days.
4. In Jarvis's Settings, connect your calendar again, and download the clap
   helper again, so that it opens the new address.

Jarvis has no password. He only listens inside the server, and Tailscale lets in
only the computers signed in to your account. Do not open port 8000 to the
internet.

| To | Run on the server |
| --- | --- |
| put him to sleep | `systemctl disable --now jarvis` |
| wake him up | `systemctl enable --now jarvis` |
| see what he is doing | `journalctl -u jarvis -n 50` |
| change the Groq key | edit `/etc/jarvis.env`, then `systemctl restart jarvis` |
