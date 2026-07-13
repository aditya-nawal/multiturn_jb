
# Manual Setup of WindSurf SSH Server on NUS DGX (Proxy Block Bypass)

> **Goal**: WindSurf/VS Code Remote SSH server could not auto-download its binary due to HTTPS being blocked on the DGX. This guide explains how we manually preloaded the server to bypass the restriction.

---

## 🌐 Problem

When launching a WindSurf (Codeium) SSH session from VS Code:

```
Error downloading server from https://windsurf-stable.codeiumdata.com/...
installation failed.
SSH server closed unexpectedly.
```

---

## ✅ Solution: Manually install the WindSurf server on the DGX

### 1. 🔽 Download the server tarball on your laptop

From the error log, copy the full URL and run:

```bash
curl -LO https://windsurf-stable.codeiumdata.com/linux-reh-x64/stable/9a3d24f8ef44e756d945e890becee97bc90c6482/windsurf-reh-linux-x64-1.12.6.tar.gz
```

---

### 2. 🚀 Copy it to the DGX server

```bash
scp -P $DGX_PORT windsurf-reh-linux-x64-1.12.6.tar.gz $DGX_USER@$DGX_HOST:/tmp/
```

Replace `<DGX-IP>` with the actual IP address of your DGX machine.

---

### 3. 📁 Locate the expected install path on DGX

SSH into the DGX and confirm the folder created by WindSurf:

```bash
cd ~/.windsurf-server/bin/
ls
# You should see a folder like:
# 8cb7f313303c8b35844a56b6fe0f76e508261569
```

---

### 4. 📦 Extract the tarball into that folder

```bash
cd ~/.windsurf-server/bin/8cb7f313303c8b35844a56b6fe0f76e508261569/
tar -xvzf /tmp/windsurf-reh-linux-x64-1.12.6.tar.gz
```

---

### 5. ✅ Retry the SSH connection from VS Code

Now that the server binary is in place, WindSurf will skip the download and connect successfully.

---

## 🧪 Optional: Proxy Debugging Tip

If needed, test the failing URL from DGX through your laptop proxy:

```bash
curl -x http://172.24.130.196:8888 -I https://windsurf-stable.codeiumdata.com/...
```

---

## ✍️ Summary

| Step | Action |
|------|--------|
| Downloaded tarball | On laptop via direct curl |
| Transferred to DGX | Using `scp` |
| Located install path | `~/.windsurf-server/bin/<commit-id>/` |
| Extracted manually | Used `tar -xvzf` |
| Verified success | Reconnected via VS Code |

> **Author**: Naren & ChatGPT (May 27, 2025)
