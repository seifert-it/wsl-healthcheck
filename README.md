# wslhc – WSL Healthcheck

**wslhc** ist ein kleines Python-Tool zur Diagnose von  
**Windows Subsystem for Linux (WSL)** unter Windows.

Es prüft typische Problemstellen wie:
- DNS
- Speicherplatz
- Netzwerk
- Arbeitsspeicher
- APT-Status

und gibt die Ergebnisse übersichtlich im Terminal aus  
(optional auch als JSON).

Das Tool ist bewusst **einfach gehalten**:
- eine Python-Datei
- keine Installation als Paket
- sofort nutzbar

---

## Motivation

WSL ist extrem praktisch, verhält sich aber im Alltag manchmal „komisch“:
- DNS funktioniert plötzlich nicht mehr
- WSL läuft im Hintergrund weiter
- Speicherplatz ist voll
- Updates hängen

`wslhc` soll helfen, **schnell einen Überblick** zu bekommen,  
ohne lange manuell Kommandos zusammenzusuchen.

---

## Voraussetzungen

- Windows 10 oder 11
- WSL installiert (`wsl --install`)
- Python **≥ 3.10**
- Eine Linux-Distro in WSL (z. B. Ubuntu)

In der WSL-Distro sollten folgende Standard-Tools vorhanden sein:
- `bash`
- `df`
- `free`
- `ip`
- `getent`
- `apt-get` (für APT-Checks)

---

## Installation

Keine Installation notwendig.

Repository klonen oder Datei herunterladen:

```bash
git clone https://github.com/<deinname>/wslhc.git
cd wslhc
