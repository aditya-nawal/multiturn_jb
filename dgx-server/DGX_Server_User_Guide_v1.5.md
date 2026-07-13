
# DGX Server User Guide (v1.5) - Markdown Summary

## 1. Server Information

### DGX Server Specs

| Server | CPU              | GPU             | RAM   | Disk | IP Address       |
|--------|------------------|------------------|-------|------|------------------|
| DGX-1  | 2 × AMD 64-core  | 8 × A100-80GB    | 2 TB  | 30 TB| 10.246.80.14     |
| DGX-2  | 2 × AMD 64-core  | 8 × A100-80GB    | 2 TB  | 30 TB| 10.246.80.2      |

### Container Environment
- Each user operates in their own **LXC container**.
- OS: **Ubuntu 22.04**
- Users have `sudo` rights in their container.
- Shared disk: `/raid/share/your/folder`

---

## 2. Access the Server

### 2.1 SSH Access

```bash
ssh [username]@10.246.80.14 -p [port]  # DGX-1
ssh [username]@10.246.80.2 -p [port]   # DGX-2
```

- Default password: `[username]123456`

### 2.2 Change Password

```bash
sudo passwd [username]
```

---

## 3. Data Transfer

### Upload

```bash
scp -P [port] -r /local/path [username]@10.246.80.14:/remote/path  # DGX-1
scp -P [port] -r /local/path [username]@10.246.80.2:/remote/path   # DGX-2
```

### Download

```bash
scp -P [port] -r [username]@10.246.80.14:/remote/path /local/path  # DGX-1
scp -P [port] -r [username]@10.246.80.2:/remote/path /local/path   # DGX-2
```

---

## 4. Python Environment (Anaconda Recommended)

### 4.1 Create Environment

```bash
conda create --name mycondaenv python=3.10
conda activate mycondaenv
```

### 4.2 Install Packages

```bash
pip install torch torchvision torchaudio
```

### 4.3 Run Python Code

```bash
python mycode.py
```

---

## 5. Jupyter Notebook Server

### 5.1 Create SSH Tunnel

```bash
ssh -L 8888:localhost:8888 [username]@10.246.80.14 -p [port]  # DGX-1
ssh -L 8888:localhost:8888 [username]@10.246.80.2 -p [port]   # DGX-2
```

### 5.2 Initialize Jupyter

```bash
conda activate mycondaenv
jupyter-notebook --generate-config
jupyter-notebook password
```

### 5.3 Start Jupyter Server

```bash
jupyter-notebook --no-browser
# OR on custom port
jupyter-notebook --no-browser --port 12345
```

- Open URL: [http://127.0.0.1:8888/tree](http://127.0.0.1:8888/tree)

---

## 6. MATLAB R2023a

### 6.1 Install Support

```bash
sudo apt install libxt6 matlab-support
```

- MATLAB Path: `/raid/software/MATLAB/R2023a`

### 6.2 Download License

- Get license from [MathWorks License Center](https://www.mathworks.com/licensecenter)
- Use NUS account
- Host ID = MAC address (`ifconfig | grep 'ether'`)

### 6.3 Activate MATLAB

```bash
mkdir -p /home/[username]/.matlab/R2023a_licenses

# Upload license from your computer
scp -P [port] /license/path [username]@[ip]:/home/[username]/.matlab/R2023a_licenses/
```

**Create `activation_properties.ini`:**

```ini
isSilent=true
activateCommand=activateOffline
licenseFile=/home/[username]/.matlab/R2023a_licenses/license.lic
fileInstallationKey=YOUR_LONG_KEY_HERE
```

**Activate:**

```bash
/raid/software/MATLAB/R2023a/bin/activate_matlab.sh -propertiesFile activation_properties.ini
matlab -nodesktop
```

### 6.4 Install MATLAB Engine for Python

```bash
cd /raid/software/MATLAB/R2023a/extern/engines/python/
pip install .
```

---

## 7. Remote Desktop

### 7.1 Install Desktop

```bash
sudo apt install --no-install-recommends ubuntu-desktop
sudo apt install xrdp
sudo systemctl enable --now xrdp
```

### 7.2 Connect to Desktop

```bash
ssh -L 3389:localhost:3389 [username]@10.246.80.14 -p [port]  # DGX-1
ssh -L 3389:localhost:3389 [username]@10.246.80.2 -p [port]   # DGX-2
```

- Windows: use `mstsc`
- Ubuntu: use `Remmina`
- Remote address: `localhost:3389`

---

## 8. Docker & NVIDIA Toolkit

### 8.1 Install Docker

```bash
sudo apt update
sudo dpkg -i /raid/share/docker/*
sudo apt-get install -f
sudo dpkg -i /raid/share/docker/*
```

### 8.2 Configure NVIDIA Toolkit

```bash
sudo nvidia-ctk runtime configure --runtime=docker
sudo systemctl restart docker.service
```
