# What To Do If Your Proxy IP Changes

> **Note:** These instructions have not yet been fully verified by the user. Please use with caution and confirm each step in your environment.

If your laptop's IP address changes (e.g., after a reboot, network switch, or DHCP lease renewal), follow these steps to restore proxy connectivity for the DGX server and other dependent systems.

---

## 1. Find Your New IP Address

On your laptop (the proxy server), run:

```bash
ip addr show
```

or

```bash
hostname -I
```

Identify the IP address associated with the network interface that is accessible to the DGX server (usually `eth0`, `wlan0`, or similar).

---

## 2. Update Proxy Environment Variables

On the DGX server (or any client using your proxy), update the environment variables to use the new IP address:

```bash
export http_proxy="http://<NEW_IP>:8888"
export https_proxy="$http_proxy"
```

You can add these lines to your shell profile (e.g., `.bashrc`, `.bash_profile`, or `.zshrc`) for persistence, or update them in your current shell session.

---

## 3. Update Systemd Service Files (if used)

If you have systemd services (e.g., Ollama) configured to use the proxy, update their environment settings:

Edit the service file (e.g., `/etc/systemd/system/ollama.service`):

```
Environment="HTTPS_PROXY=http://<NEW_IP>:8888"
Environment="https_proxy=http://<NEW_IP>:8888"
```

After editing, reload the systemd daemon and restart the service:

```bash
sudo systemctl daemon-reload
sudo systemctl restart ollama
```

---

## 4. Restart Tinyproxy (if needed)

If the network interface changed, you may need to restart Tinyproxy on your laptop:

```bash
sudo systemctl restart tinyproxy
```

---

## 5. Verify Connectivity

- On the DGX server, test internet access:
  ```bash
  curl -I https://www.google.com
  ```
  or test your event extraction/email scripts.
- Check Tinyproxy logs for errors (on your laptop):
  ```bash
  sudo journalctl -u tinyproxy
  ```

---

## 6. Troubleshooting

- Double-check that the firewall allows incoming connections to port 8888 on your laptop.
- Ensure the DGX server can reach your laptop's new IP (try `ping <NEW_IP>` from DGX).
- Confirm that all relevant environment variables and service files reference the new IP.

---

## Summary Checklist

- [ ] Find new IP address
- [ ] Update `http_proxy` and `https_proxy` variables on DGX
- [ ] Edit and reload systemd service files if needed
- [ ] Restart Tinyproxy if network interface changed
- [ ] Verify connectivity from DGX

---

Keep this file for quick reference whenever your proxy IP changes!
