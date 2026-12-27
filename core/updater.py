"""Auto-actualizador seguro para LEDCOM IoT Spooler desde GitHub Releases."""
from __future__ import annotations

import hashlib
import logging
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import httpx

from config import APP_DIR, DATA_DIR, IS_FROZEN, RESOURCE_DIR

logger = logging.getLogger("ledcom_iot.updater")

DEFAULT_GITHUB_REPO = "darsDeveloper/ledcom-iot-spooler"
ASSET_NAME = "LEDCOM-IoT-Spooler.exe"
SHA_ASSET_NAME = "SHA256SUMS.txt"


def get_current_version() -> str:
    """Lee la versión actual desde el archivo VERSION (empaquetado o en raíz)."""
    for candidate in (RESOURCE_DIR / "VERSION", APP_DIR / "VERSION"):
        if candidate.exists():
            txt = candidate.read_text(encoding="utf-8").strip()
            if txt:
                return txt
    return "1.1.0"


def _parse_semver(version_str: str) -> Tuple[int, ...]:
    """Extrae la tupla numérica de versión (ej. 'v1.2.3-20261227-abc' -> (1, 2, 3))."""
    m = re.search(r"(\d+(?:\.\d+)+)", str(version_str or ""))
    if not m:
        return (0,)
    return tuple(int(p) for p in m.group(1).split("."))


def is_newer_version(current_ver: str, latest_tag: str) -> bool:
    """Retorna True únicamente si la versión semántica de latest_tag es estrictamente mayor que current_ver."""
    cur_t = _parse_semver(current_ver)
    lat_t = _parse_semver(latest_tag)
    return lat_t > cur_t


def compute_file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def parse_sha256sums(content: str, filename: str = ASSET_NAME) -> Optional[str]:
    """Extrae el hash SHA-256 esperado para filename desde SHA256SUMS.txt."""
    for line in (content or "").splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) >= 2 and parts[-1].lstrip("*").lower().endswith(filename.lower()):
            candidate = parts[0].strip().lower()
            if re.fullmatch(r"[0-9a-f]{64}", candidate):
                return candidate
        elif len(parts) == 1 and re.fullmatch(r"[0-9a-f]{64}", parts[0].lower()):
            return parts[0].lower()
    return None


def check_for_updates(github_repo: str = DEFAULT_GITHUB_REPO, timeout: float = 10.0) -> Dict[str, Any]:
    """Consulta el último Release publicado en GitHub."""
    current = get_current_version()
    repo = (github_repo or DEFAULT_GITHUB_REPO).strip()
    api_url = f"https://api.github.com/repos/{repo}/releases/latest"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"LEDCOM-IoT-Spooler/{current}",
    }
    try:
        with httpx.Client(timeout=timeout, follow_redirects=True) as client:
            r = client.get(api_url, headers=headers)
            if r.status_code == 404:
                return {
                    "status": "ok",
                    "current_version": current,
                    "is_frozen": IS_FROZEN,
                    "update_available": False,
                    "latest_tag": None,
                    "message": "Aún no hay Releases publicados en GitHub.",
                }
            r.raise_for_status()
            rel = r.json()
    except Exception as exc:
        logger.warning("Error consultando GitHub Releases: %s", exc)
        return {
            "status": "error",
            "current_version": current,
            "is_frozen": IS_FROZEN,
            "update_available": False,
            "message": f"No se pudo consultar GitHub Releases: {exc}",
        }

    tag = str(rel.get("tag_name") or "").strip()
    assets = rel.get("assets") or []
    exe_asset = next((a for a in assets if str(a.get("name") or "").lower() == ASSET_NAME.lower()), None)
    sha_asset = next((a for a in assets if str(a.get("name") or "").lower() == SHA_ASSET_NAME.lower()), None)

    return {
        "status": "ok",
        "current_version": current,
        "is_frozen": IS_FROZEN,
        "latest_tag": tag,
        "latest_name": rel.get("name") or tag,
        "published_at": rel.get("published_at") or "",
        "release_notes": rel.get("body") or "",
        "html_url": rel.get("html_url") or "",
        "download_url": exe_asset.get("browser_download_url") if exe_asset else None,
        "sha256_url": sha_asset.get("browser_download_url") if sha_asset else None,
        "asset_size_bytes": exe_asset.get("size") if exe_asset else 0,
        "update_available": bool(exe_asset and is_newer_version(current, tag)),
    }


def download_and_verify_update(
    download_url: str,
    sha256_url: Optional[str] = None,
    dest_dir: Optional[Path] = None,
    timeout: float = 120.0,
) -> Dict[str, Any]:
    """Descarga el nuevo ejecutable y verifica su hash SHA-256 contra SHA256SUMS.txt."""
    if not download_url:
        return {"status": "error", "message": "No hay URL de descarga disponible para LEDCOM-IoT-Spooler.exe."}

    updates_dir = dest_dir or (DATA_DIR / "updates")
    updates_dir.mkdir(parents=True, exist_ok=True)
    target_path = updates_dir / "LEDCOM-IoT-Spooler.new.exe"
    headers = {"User-Agent": f"LEDCOM-IoT-Spooler/{get_current_version()}"}

    try:
        with httpx.Client(timeout=timeout, follow_redirects=True) as client:
            with client.stream("GET", download_url, headers=headers) as resp:
                resp.raise_for_status()
                with target_path.open("wb") as f:
                    for chunk in resp.iter_bytes(chunk_size=65536):
                        if chunk:
                            f.write(chunk)

            computed_hash = compute_file_sha256(target_path)
            expected_hash = None
            if sha256_url:
                sha_resp = client.get(sha256_url, headers=headers)
                sha_resp.raise_for_status()
                expected_hash = parse_sha256sums(sha_resp.text, ASSET_NAME)
                if expected_hash and computed_hash != expected_hash:
                    target_path.unlink(missing_ok=True)
                    return {
                        "status": "error",
                        "message": (
                            f"Verificación SHA-256 falló (archivo corrupto o incompleto). "
                            f"Esperado: {expected_hash[:12]}... | Recibido: {computed_hash[:12]}..."
                        ),
                    }

        return {
            "status": "ok",
            "file_path": str(target_path),
            "size_bytes": target_path.stat().st_size,
            "sha256": computed_hash,
            "sha256_verified": bool(expected_hash),
        }
    except Exception as exc:
        target_path.unlink(missing_ok=True)
        logger.exception("Error descargando actualización")
        return {"status": "error", "message": f"Error descargando actualización: {exc}"}


def launch_windows_self_update(new_exe_path: Path) -> Dict[str, Any]:
    """
    Genera y lanza un script PowerShell desacoplado que:
      1. Espera a que termine el proceso Python y el bootloader padre de PyInstaller (--onefile).
      2. Reintenta mover el .exe actual a .bak hasta que Windows libere el lock (hasta 30s).
      3. Mueve el nuevo ejecutable a su lugar (con rollback automático si falla).
      4. Relanza el nuevo LEDCOM-IoT-Spooler.exe y registra traza en logs/updater.log.
    """
    if not IS_FROZEN or sys.platform != "win32":
        return {
            "status": "ok",
            "restarting": False,
            "message": (
                f"Actualización descargada y verificada en {new_exe_path}. "
                "El reemplazo automático solo aplica cuando se ejecuta desde LEDCOM-IoT-Spooler.exe."
            ),
        }

    current_exe = Path(sys.executable).resolve()
    backup_exe = current_exe.with_suffix(".exe.bak")
    log_file = APP_DIR / "logs" / "updater.log"
    pid = os.getpid()
    ps1_path = new_exe_path.parent / "apply_update.ps1"

    def _ps_quote(p: Path) -> str:
        return str(p).replace("'", "''")

    ps1_content = (
        "$ErrorActionPreference = 'Stop'\r\n"
        f"$pidToWait = {pid}\r\n"
        f"$curr = '{_ps_quote(current_exe)}'\r\n"
        f"$bak  = '{_ps_quote(backup_exe)}'\r\n"
        f"$new  = '{_ps_quote(new_exe_path.resolve())}'\r\n"
        f"$log  = '{_ps_quote(log_file)}'\r\n"
        f"$self = '{_ps_quote(ps1_path.resolve())}'\r\n"
        "function Write-Log($msg) {\r\n"
        "  $ts = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'\r\n"
        "  Add-Content -Path $log -Value \"$ts [UPDATER] $msg\" -Encoding UTF8 -ErrorAction SilentlyContinue\r\n"
        "}\r\n"
        "Write-Log \"Iniciando reemplazo de $curr (esperando PID $pidToWait)...\"\r\n"
        "for ($i = 0; $i -lt 30; $i++) {\r\n"
        "  if (-not (Get-Process -Id $pidToWait -ErrorAction SilentlyContinue)) { break }\r\n"
        "  Start-Sleep -Milliseconds 500\r\n"
        "}\r\n"
        "# Esperar a que el bootloader padre de PyInstaller (--onefile) suelte el lock del .exe\r\n"
        "$swapped = $false\r\n"
        "for ($attempt = 1; $attempt -le 30; $attempt++) {\r\n"
        "  try {\r\n"
        "    if (Test-Path $bak) { Remove-Item -Path $bak -Force -ErrorAction SilentlyContinue }\r\n"
        "    Move-Item -Path $curr -Destination $bak -Force\r\n"
        "    Move-Item -Path $new -Destination $curr -Force\r\n"
        "    $swapped = $true\r\n"
        "    Write-Log \"Binario reemplazado con exito en intento $attempt.\"\r\n"
        "    break\r\n"
        "  } catch {\r\n"
        "    Write-Log \"Intento $attempt esperando lock: $($_.Exception.Message)\"\r\n"
        "    if (-not (Test-Path $curr) -and (Test-Path $bak)) {\r\n"
        "      Move-Item -Path $bak -Destination $curr -Force -ErrorAction SilentlyContinue\r\n"
        "    }\r\n"
        "    Start-Sleep -Seconds 1\r\n"
        "  }\r\n"
        "}\r\n"
        "if (-not $swapped) {\r\n"
        "  Write-Log \"ERROR: No se pudo reemplazar $curr tras 30 intentos. Restaurando.\"\r\n"
        "  if (-not (Test-Path $curr) -and (Test-Path $bak)) {\r\n"
        "    Move-Item -Path $bak -Destination $curr -Force -ErrorAction SilentlyContinue\r\n"
        "  }\r\n"
        "}\r\n"
        "Write-Log \"Relanzando $curr...\"\r\n"
        "# Limpiar variables internas de PyInstaller para que el nuevo .exe cree su propio _MEI\r\n"
        "Remove-Item Env:_MEIPASS -ErrorAction SilentlyContinue\r\n"
        "Remove-Item Env:_MEIPASS2 -ErrorAction SilentlyContinue\r\n"
        "Get-ChildItem Env:_PYI_* -ErrorAction SilentlyContinue | Remove-Item -ErrorAction SilentlyContinue\r\n"
        "Start-Process -FilePath $curr -WorkingDirectory (Split-Path $curr)\r\n"
        "Remove-Item -Path $self -Force -ErrorAction SilentlyContinue\r\n"
    )
    ps1_path.write_text(ps1_content, encoding="utf-8")

    # Construir entorno limpio sin variables internas de PyInstaller (_MEIPASS2, _PYI_*)
    clean_env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith("_PYI_") and k.upper() not in ("_MEIPASS", "_MEIPASS2")
    }
    if "PATH" in clean_env:
        clean_env["PATH"] = os.pathsep.join(
            p for p in clean_env["PATH"].split(os.pathsep) if "_MEI" not in p.upper()
        )

    # En Win32 CreateProcessW, DETACHED_PROCESS y CREATE_NO_WINDOW son mutuamente excluyentes (WinError 87).
    # Usar CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP desacopla el proceso sin ventana limpiamente.
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(
        [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-WindowStyle",
            "Hidden",
            "-File",
            str(ps1_path),
        ],
        env=clean_env,
        creationflags=creation_flags,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
    )
    return {
        "status": "ok",
        "restarting": True,
        "message": "Actualización verificada (SHA-256 OK). Reiniciando servicio en la nueva versión...",
    }
