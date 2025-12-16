"""
VPS Photo Service

Fetches DR photos from remote VPS via SSH/SCP.
Photos are cached locally in data/dr_photos/ for performance.

Environment Variables:
    VPS_PHOTO_HOST: VPS hostname/IP (default: 72.61.197.178)
    VPS_PHOTO_USER: SSH username (default: root)
    VPS_PHOTO_PATH: Remote photo directory
    VPS_PHOTO_PASSWORD: SSH password
"""

import os
import asyncio
import subprocess
from pathlib import Path
from typing import List, Dict, Optional
from datetime import datetime
from functools import lru_cache
import json

# Load environment variables
from dotenv import load_dotenv
PROJECT_ROOT = Path(__file__).parent.parent.parent.parent
load_dotenv(PROJECT_ROOT / ".env")

from loguru import logger

# Configuration (read after dotenv is loaded)
VPS_HOST = os.getenv("VPS_PHOTO_HOST", "72.61.197.178")
VPS_USER = os.getenv("VPS_PHOTO_USER", "root")
VPS_PATH = os.getenv("VPS_PHOTO_PATH", "/var/lib/docker/volumes/boss-vps_dr_photos/_data")
VPS_PASSWORD = os.getenv("VPS_PHOTO_PASSWORD", "")

# Local cache directory
PROJECT_ROOT = Path(__file__).parent.parent.parent.parent
LOCAL_CACHE_DIR = PROJECT_ROOT / "data" / "dr_photos"

# Ensure cache directory exists
LOCAL_CACHE_DIR.mkdir(parents=True, exist_ok=True)

# Photo code to step mapping
PHOTO_CODE_TO_STEP = {
    "ph_prop": 1,
    "ph_hh1": 2,
    "ph_hh2": 2,
    "ph_conn1": 2,
    "ph_outs": 3,
    "ph_hm_ln": 3,
    "ph_hm_en": 4,
    "ph_wall": 5,
    "ph_cbl_r": 6,
    "ph_powm1": 7,
    "ph_powm2": 7,
    "ph_drop": 8,
    "ph_ups": 9,
    "ph_after": 10,
    "ph_bl": 11,
    "ph_sign1": 11,
    "ph_sign2": 11,
}


def _run_ssh_command(command: str, timeout: int = 30) -> tuple[bool, str]:
    """Run SSH command via sshpass for password auth."""
    if not VPS_PASSWORD:
        logger.error("VPS_PHOTO_PASSWORD not set")
        return False, "VPS password not configured"

    ssh_cmd = [
        "sshpass", "-p", VPS_PASSWORD,
        "ssh",
        "-o", "StrictHostKeyChecking=no",
        "-o", "PreferredAuthentications=password",
        "-o", "PubkeyAuthentication=no",
        "-o", "ConnectTimeout=10",
        f"{VPS_USER}@{VPS_HOST}",
        command
    ]

    try:
        result = subprocess.run(
            ssh_cmd,
            capture_output=True,
            text=True,
            timeout=timeout
        )
        if result.returncode == 0:
            return True, result.stdout
        else:
            logger.error(f"SSH command failed: {result.stderr}")
            return False, result.stderr
    except subprocess.TimeoutExpired:
        logger.error(f"SSH command timed out: {command}")
        return False, "Command timed out"
    except Exception as e:
        logger.error(f"SSH command error: {e}")
        return False, str(e)


async def list_vps_drs() -> List[Dict]:
    """List all DRs available on VPS."""
    command = f"ls -1 {VPS_PATH} | grep -E '^DR[0-9]+$'"
    
    loop = asyncio.get_event_loop()
    success, output = await loop.run_in_executor(None, _run_ssh_command, command)
    
    if not success:
        logger.warning(f"Failed to list VPS DRs: {output}")
        return []
    
    drs = []
    for dr_name in output.strip().split("\n"):
        if dr_name.startswith("DR"):
            drs.append({
                "dr_number": dr_name,
                "project": "VPS",  # Default project for VPS photos
            })
    
    return drs


async def list_vps_photos(dr_number: str) -> List[Dict]:
    """List all photos for a DR from VPS."""
    remote_dr_path = f"{VPS_PATH}/{dr_number}"
    command = f"ls -la {remote_dr_path}/*.jpg 2>/dev/null || echo ''"
    
    loop = asyncio.get_event_loop()
    success, output = await loop.run_in_executor(None, _run_ssh_command, command)
    
    if not success or not output.strip():
        return []
    
    photos = []
    for line in output.strip().split("\n"):
        if not line or not ".jpg" in line:
            continue
        
        # Parse ls -la output: -rw-r--r-- 1 root root 251864 Dec 15 06:54 filename.jpg
        parts = line.split()
        if len(parts) < 9:
            continue
        
        filename = parts[-1]
        # Extract just the filename if full path is returned
        if "/" in filename:
            filename = filename.split("/")[-1]
        size_bytes = int(parts[4]) if parts[4].isdigit() else 0
        
        # Parse photo code from filename: DR1854832_ph_prop_1847616.jpg
        step_number = 0
        sub_step = None
        photo_code = None
        
        name_parts = filename.replace(".jpg", "").split("_")
        for i, part in enumerate(name_parts):
            if part == "ph" and i + 1 < len(name_parts):
                photo_code = f"ph_{name_parts[i + 1]}"
                # Handle multi-part codes
                if i + 2 < len(name_parts) and name_parts[i + 2] in ["en", "ln", "r"]:
                    photo_code = f"ph_{name_parts[i + 1]}_{name_parts[i + 2]}"
                break
        
        if photo_code and photo_code in PHOTO_CODE_TO_STEP:
            step_number = PHOTO_CODE_TO_STEP[photo_code]
            
            # Determine sub-step
            if photo_code in ["ph_hh1", "ph_conn1"]:
                sub_step = "A"
            elif photo_code == "ph_hh2":
                sub_step = "B"
            elif photo_code == "ph_powm1":
                sub_step = "A"
            elif photo_code == "ph_powm2":
                sub_step = "B"
            elif photo_code == "ph_sign1":
                sub_step = "A"
            elif photo_code == "ph_sign2":
                sub_step = "B"
        
        photos.append({
            "filename": filename,
            "path": f"/api/v1/dr-dashboard/photos/{dr_number}/{filename}",
            "step_number": step_number,
            "sub_step": sub_step,
            "photo_code": photo_code,
            "size_bytes": size_bytes,
            "timestamp": datetime.now(),  # Could parse from ls output
            "is_vps": True,
        })
    
    # Sort by step number
    photos.sort(key=lambda x: (x["step_number"], x.get("sub_step") or ""))
    return photos


async def fetch_vps_photo(dr_number: str, filename: str) -> Optional[bytes]:
    """Fetch a single photo from VPS and cache locally."""
    # Check local cache first
    local_dr_dir = LOCAL_CACHE_DIR / dr_number
    local_path = local_dr_dir / filename
    
    if local_path.exists():
        logger.debug(f"Serving cached photo: {local_path}")
        return local_path.read_bytes()
    
    # Fetch from VPS
    remote_path = f"{VPS_PATH}/{dr_number}/{filename}"
    
    # Ensure local directory exists
    local_dr_dir.mkdir(parents=True, exist_ok=True)
    
    # Use scp to fetch the file
    scp_cmd = [
        "sshpass", "-p", VPS_PASSWORD,
        "scp",
        "-o", "StrictHostKeyChecking=no",
        "-o", "PreferredAuthentications=password",
        "-o", "PubkeyAuthentication=no",
        f"{VPS_USER}@{VPS_HOST}:{remote_path}",
        str(local_path)
    ]
    
    loop = asyncio.get_event_loop()
    try:
        result = await loop.run_in_executor(
            None,
            lambda: subprocess.run(scp_cmd, capture_output=True, timeout=60)
        )
        
        if result.returncode == 0 and local_path.exists():
            logger.info(f"Fetched and cached: {dr_number}/{filename}")
            return local_path.read_bytes()
        else:
            logger.error(f"SCP failed: {result.stderr.decode()}")
            return None
    except Exception as e:
        logger.error(f"Failed to fetch photo {dr_number}/{filename}: {e}")
        return None


async def sync_dr_photos(dr_number: str) -> bool:
    """Sync all photos for a DR from VPS to local cache."""
    remote_path = f"{VPS_PATH}/{dr_number}/"
    local_dr_dir = LOCAL_CACHE_DIR / dr_number
    local_dr_dir.mkdir(parents=True, exist_ok=True)
    
    # Use rsync if available, otherwise scp
    rsync_cmd = [
        "sshpass", "-p", VPS_PASSWORD,
        "rsync", "-avz", "--progress",
        "-e", "ssh -o StrictHostKeyChecking=no -o PreferredAuthentications=password -o PubkeyAuthentication=no",
        f"{VPS_USER}@{VPS_HOST}:{remote_path}",
        str(local_dr_dir) + "/"
    ]
    
    loop = asyncio.get_event_loop()
    try:
        result = await loop.run_in_executor(
            None,
            lambda: subprocess.run(rsync_cmd, capture_output=True, timeout=300)
        )
        
        if result.returncode == 0:
            logger.info(f"Synced all photos for {dr_number}")
            return True
        else:
            logger.error(f"Rsync failed for {dr_number}: {result.stderr.decode()}")
            return False
    except Exception as e:
        logger.error(f"Failed to sync {dr_number}: {e}")
        return False


def get_cached_photo_path(dr_number: str, filename: str) -> Optional[Path]:
    """Get path to cached photo if it exists."""
    local_path = LOCAL_CACHE_DIR / dr_number / filename
    if local_path.exists():
        return local_path
    return None


async def get_vps_dr_info(dr_number: str) -> Optional[Dict]:
    """Get info about a specific DR from VPS."""
    photos = await list_vps_photos(dr_number)
    
    if not photos:
        return None
    
    return {
        "dr_number": dr_number,
        "project": "VPS",
        "photo_count": len(photos),
        "photos": photos,
        "last_activity": max(p["timestamp"] for p in photos) if photos else datetime.now(),
    }
