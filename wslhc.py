import shutil
import subprocess
from dataclasses import dataclass
from typing import List, Optional
import argparse
import json


# ----------------------------
# Basics: availability + runner
# ----------------------------

def ensure_wsl_available() -> str:
    """
    Returns the path to wsl.exe if available, otherwise raises an error.
    """
    wsl_path = shutil.which("wsl")
    if wsl_path is None:
        raise RuntimeError("wsl.exe wurde nicht gefunden. Starte das Script unter Windows.")
    return wsl_path


def run_command_windows(argv: List[str], timeout: int = 30) -> subprocess.CompletedProcess:
    """
    Runs a Windows command (argv list) and returns the CompletedProcess.
    """
    return subprocess.run(
        argv,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def run_wsl(command_text: str, distro: Optional[str] = None, timeout: int = 30) -> str:
    """
    Runs a Linux command inside WSL via bash -lc and returns stdout (stripped).
    Uses /usr/bin/env bash to ensure we get bash, and uses -lc for a consistent environment.
    """
    ensure_wsl_available()

    if distro:
        argv = ["wsl", "-d", distro, "--exec", "bash", "-lc", command_text]
    else:
        argv = ["wsl", "--exec", "bash", "-lc", command_text]

    result = run_command_windows(argv, timeout=timeout)

    if result.returncode != 0:
        stderr = (result.stderr or "").strip()
        stdout = (result.stdout or "").strip()
        msg = (
            "WSL-Befehl fehlgeschlagen.\n"
            f"Command: {command_text}\n"
            f"Returncode: {result.returncode}\n"
            f"stdout: {stdout}\n"
            f"stderr: {stderr}\n"
        )
        raise RuntimeError(msg)

    return (result.stdout or "").strip()


def list_distros() -> List[str]:
    """
    Lists installed WSL distros (names).
    """
    ensure_wsl_available()
    p = run_command_windows(["wsl", "-l", "-q"], timeout=10)
    lines = [ln.strip() for ln in (p.stdout or "").splitlines() if ln.strip()]
    return lines


# ----------------------------
# Check model
# ----------------------------

@dataclass
class CheckResult:
    name: str
    ok: bool
    details: str
    hint: str = ""


# ----------------------------
# Checks
# ----------------------------

def check_disk_root(distro: Optional[str] = None, warn_pct: int = 90) -> CheckResult:
    line = run_wsl("df -h / | tail -n 1", distro=distro)
    parts = line.split()

    if len(parts) < 5:
        return CheckResult(
            name="Disk /",
            ok=False,
            details=f"Unerwartetes df-Format: {line}",
            hint="Prüfe manuell in WSL: df -h /",
        )

    use_pct = parts[4]  # e.g. "25%"
    try:
        pct = int(use_pct.replace("%", ""))
    except ValueError:
        return CheckResult(
            name="Disk /",
            ok=False,
            details=f"Konnte Prozentwert nicht lesen: {use_pct} | {line}",
            hint="Prüfe manuell in WSL: df -h /",
        )

    ok = pct < warn_pct
    hint = "Platz wird knapp. Lösche alte Dateien / Docker-Images / apt cache." if not ok else ""
    return CheckResult(
        name="Disk /",
        ok=ok,
        details=f"Belegung: {pct}% | {line}",
        hint=hint,
    )


def check_memory(distro: Optional[str] = None) -> CheckResult:
    out = run_wsl("free -h", distro=distro)
    return CheckResult(
        name="Memory",
        ok=True,
        details=out,
        hint="Bei Problemen: viele Prozesse? Browser/VMs? WSL ggf. neu starten.",
    )


def check_dns(distro: Optional[str] = None) -> CheckResult:
    # Prefer getent for libc resolver check
    try:
        out = run_wsl("getent hosts google.com | head -n 1", distro=distro)
        if out.strip():
            return CheckResult(name="DNS", ok=True, details=out)
    except RuntimeError:
        pass 

    resolv = ""
    try:
        resolv = run_wsl("cat /etc/resolv.conf 2>/dev/null || echo '<no resolv.conf>'", distro=distro)
    except Exception:
        resolv = "<konnte resolv.conf nicht lesen>"

    details = "DNS lookup fehlgeschlagen.\n\n/etc/resolv.conf:\n" + resolv
    hint = (
        "Typischer Fix: wsl --shutdown und erneut starten. "
        "Wenn dauerhaft: resolv.conf-Handling prüfen (WSL DNS/Network)."
    )
    return CheckResult(name="DNS", ok=False, details=details, hint=hint)


def check_network_route(distro: Optional[str] = None) -> CheckResult:
    out = run_wsl("ip route | head -n 5", distro=distro)
    ok = "default" in out
    hint = "" if ok else "Keine Default-Route sichtbar. Netzwerk/WSL neu starten: wsl --shutdown."
    return CheckResult(name="Network route", ok=ok, details=out, hint=hint)


def check_apt_simulation(distro: Optional[str] = None) -> CheckResult:
    # Simulation only; doesn't change system
    out = run_wsl(
        "command -v apt-get >/dev/null && apt-get -s upgrade | tail -n 12 || echo 'apt-get nicht verfügbar'",
        distro=distro,
        timeout=60,
    )
    return CheckResult(name="APT (sim)", ok=True, details=out, hint="Für echte Updates siehe Fix-Aktion.")


def check_wsl_identity(distro: Optional[str] = None) -> CheckResult:
    # Force Linux whoami to avoid Windows whoami.exe shadowing
    out = run_wsl("/usr/bin/whoami", distro=distro)
    return CheckResult(name="WSL user (/usr/bin/whoami)", ok=True, details=out)


def run_all_checks(distro: Optional[str] = None, only: Optional[List[str]] = None) -> List[CheckResult]:
    checks = [
        ("identity", check_wsl_identity),
        ("disk", check_disk_root),
        ("memory", check_memory),
        ("dns", check_dns),
        ("route", check_network_route),
        ("apt", check_apt_simulation),
    ]

    selected = set([c.lower() for c in only]) if only else None

    results: List[CheckResult] = []
    for key, chk in checks:
        if selected is not None and key not in selected:
            continue

        try:
            res = chk(distro=distro)  # type: ignore[arg-type]
            results.append(res)
        except subprocess.TimeoutExpired:
            results.append(CheckResult(name=key, ok=False, details="Timeout", hint="Nochmal probieren."))
        except Exception as e:
            results.append(CheckResult(name=key, ok=False, details=f"Fehler: {e}", hint="Details prüfen."))
    return results


# ----------------------------
# Fix actions (optional)
# ----------------------------

def fix_shutdown_wsl() -> str:
    """
    Shuts down all WSL instances. This runs on Windows side.
    """
    ensure_wsl_available()
    p = run_command_windows(["wsl", "--shutdown"], timeout=20)
    if p.returncode != 0:
        raise RuntimeError((p.stderr or "").strip() or "wsl --shutdown fehlgeschlagen")
    return "WSL wurde heruntergefahren (wsl --shutdown)."


def fix_apt_update_upgrade(distro: Optional[str] = None) -> str:
    """
    Runs apt update && apt upgrade -y in WSL. Requires sudo rights inside WSL.
    Note: may prompt for sudo password in a real terminal; in Spyder, prompt may not work well.
    """
    cmd = "sudo apt update && sudo apt upgrade -y"
    out = run_wsl(cmd, distro=distro, timeout=600)
    return out


# ----------------------------
# Reporting
# ----------------------------

def results_to_dict(results: List[CheckResult], distro: Optional[str]) -> dict:
    return {
        "distro": distro or "default",
        "summary": {
            "total": len(results),
            "ok": sum(1 for r in results if r.ok),
            "failed": sum(1 for r in results if not r.ok),
        },
        "checks": [
            {
                "name": r.name,
                "ok": r.ok,
                "details": r.details,
                "hint": r.hint,
            }
            for r in results
        ],
    }

def print_report(results: List[CheckResult], distro: Optional[str] = None) -> None:
    title = "WSL Healthcheck" + (f" (Distro: {distro})" if distro else " (Default Distro)")
    print("=" * len(title))
    print(title)
    print("=" * len(title))

    ok_count = sum(1 for r in results if r.ok)
    print(f"\nStatus: {ok_count}/{len(results)} Checks OK\n")

    for r in results:
        icon = "✅" if r.ok else "❌"
        print(f"{icon} {r.name}")
        print(r.details)
        if r.hint:
            print("Hinweis:", r.hint)
        print("-" * 70)
        
def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="WSL Healthcheck & Fixer (Windows-Python steuert WSL).")

    parser.add_argument(
        "--distro",
        default=None,
        help="Name der WSL-Distro (z.B. Ubuntu-22.04). Ohne Angabe: Default-Distro.",
    )

    parser.add_argument(
        "--list-distros",
        action="store_true",
        help="Listet installierte Distros auf und beendet sich.",
    )

    parser.add_argument(
        "--only",
        nargs="+",
        choices=["identity", "disk", "memory", "dns", "route", "apt"],
        help="Nur bestimmte Checks ausführen (z.B. --only dns disk).",
    )

    parser.add_argument(
        "--json",
        dest="json_path",
        default=None,
        help="Schreibt den Report zusätzlich als JSON in die angegebene Datei (z.B. report.json).",
    )

    parser.add_argument(
        "--fix",
        choices=["shutdown", "apt"],
        default=None,
        help="Führt eine Fix-Aktion aus: shutdown = wsl --shutdown, apt = sudo apt update && upgrade.",
    )

    return parser.parse_args()



# ----------------------------
# Main
# ----------------------------

if __name__ == "__main__":
    args = parse_args()

    if args.list_distros:
        try:
            distros = list_distros()
            print("Gefundene Distros:", ", ".join(distros) if distros else "<keine>")
        except Exception as e:
            print("Konnte Distros nicht lesen:", e)
        raise SystemExit(0)

    # Optional: Fix-Aktion zuerst
    if args.fix:
        try:
            if args.fix == "shutdown":
                print(fix_shutdown_wsl())
            elif args.fix == "apt":
                print(fix_apt_update_upgrade(distro=args.distro))
        except Exception as e:
            print("Fix-Aktion fehlgeschlagen:")
            print(e)
            raise SystemExit(2)

    # Checks laufen lassen
    results = run_all_checks(distro=args.distro, only=args.only)
    print_report(results, distro=args.distro)

    # Optional: JSON export
    if args.json_path:
        data = results_to_dict(results, distro=args.distro)
        with open(args.json_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        print(f"\nJSON-Report geschrieben nach: {args.json_path}")



