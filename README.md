<div align="center">

# Antigravity Linux Auto-Updater

**Google Antigravity Linux `.tar.gz` dağıtımı için bağımlılıksız Python + `systemd --user` otomatik güncelleyici.**<br>
*Zero-dependency Python + `systemd --user` automatic updater for the Linux `.tar.gz` distribution of Google Antigravity.*

[![CI](https://github.com/AlimIcten/antigravity-linux-updater/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/AlimIcten/antigravity-linux-updater/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white)
![Zero Dependencies](https://img.shields.io/badge/dependencies-stdlib%20only-2EA44F)
![Linux](https://img.shields.io/badge/Linux-x86__64%20%C2%B7%20systemd-FCC624?logo=linux&logoColor=black)

[Türkçe](#türkçe) · [English](#english)

</div>

---

## Türkçe

Google Antigravity'nin Linux `.tar.gz` kurulumu (varsayılan `~/Antigravity-x64`) için sürüm kontrolü yapan, uygulama açıkken dosyalara dokunmadan bekleyen ve güvenli atomik değişimle kurulumu güncelleyen hafif bir araçtır.

### Özellikler

- **Sıfır harici bağımlılık** — Yalnızca Python 3 standart kütüphanesi.
- **Doğrudan sürüm tespiti** — Kurulu sürümü `resources/app.asar` içinden okur.
- **Otomatik bağlantı çözümleme** — Resmi `https://antigravity.google/download` sayfasından güncel `linux-x64/Antigravity.tar.gz` bağlantısını çözer.
- **Çalışırken koruma** — `/proc/*/exe` kontrolü ile uygulama açıkken dosyalara dokunmaz, güncellemeyi "bekliyor" olarak işaretler (aynı sürüm için tek bildirim) ve uygulama kapandıktan sonra en geç 15 dakikada otomatik kurar.
- **Atomik değişim ve geri alma** — Aynı dosya sisteminde geçici dizinde açar (`tarfile` `filter="data"`), doğrular ve `.bak` + hata durumunda otomatik geri alma ile değiştirir.
- **`systemd --user` zamanlayıcısı** — `sudo` gerektirmez; güncelken günde yalnızca 1 kez kontrol eder (`--min-interval-hours 24`), güncelleme bekliyorsa 15 dakikada bir kapanışı yoklar.

### Kurulum

```bash
git clone https://github.com/AlimIcten/antigravity-linux-updater.git
cd antigravity-linux-updater
./install.sh

# Farklı kurulum dizini için:
./install.sh --install-dir /yol/Antigravity-x64
```

### Kullanım

```bash
antigravity-updater --check      # Sadece yeni sürüm kontrolü
antigravity-updater --dry-run    # Değişiklik yapmadan planı göster
antigravity-updater              # Kontrol et ve güncelleme varsa kur
antigravity-updater --force      # Aynı sürümü zorla yeniden kur
antigravity-updater --no-notify  # Masaüstü bildirimlerini kapat
```

### Durum, Loglar ve Kaldırma

```bash
systemctl --user list-timers antigravity-updater.timer
journalctl --user -u antigravity-updater.service -n 50 --no-pager

# Kurulu Antigravity'ye dokunmadan sadece güncelleyiciyi kaldırır:
./uninstall.sh
```

### Testler

```bash
python3 -m unittest tests/test_antigravity_updater.py -v
```

### Proje Yapısı

```text
antigravity_updater.py   Ana güncelleyici betiği (yalnızca stdlib)
systemd/                 systemd --user servis ve zamanlayıcı birimleri
install.sh               Kurulum betiği
uninstall.sh             Kaldırma betiği
tests/                   24 birim testi
docs/                    Tasarım / belgeler
```

### Katkı, Güvenlik ve Lisans

- **Katkı:** [CONTRIBUTING.md](CONTRIBUTING.md) · [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)
- **Güvenlik:** Açıkları herkese açık issue olarak bildirmeyin; [SECURITY.md](SECURITY.md) dosyasına bakın.
- **Lisans:** Henüz belirlenmedi. Bir lisans dosyası eklenene kadar tüm hakları saklıdır.
- **İletişim:** [@AlimIcten](https://github.com/AlimIcten)

---

## English

A zero-dependency Python + `systemd --user` updater for the Linux `.tar.gz` distribution of Google Antigravity (default `~/Antigravity-x64`).

### Features

- **Zero third-party dependencies** — Python 3 standard library only.
- **Safe in-use detection** — Checks `/proc/*/exe` and defers installation until Antigravity exits, sending at most one notification per version.
- **Atomic swap with rollback** — Extracts into a same-filesystem staging directory (`filter="data"`), verifies the binary and version, and atomically swaps with `.bak` rollback on error.
- **Rootless `systemd --user` timer** — Polls once every 24 hours when up to date, and every 15 minutes while an update is waiting for exit.

### Installation & Usage

```bash
git clone https://github.com/AlimIcten/antigravity-linux-updater.git
cd antigravity-linux-updater
./install.sh

antigravity-updater --check
antigravity-updater --dry-run
antigravity-updater
python3 -m unittest tests/test_antigravity_updater.py -v
```

### Contributing, Security & License

- **Contributing:** [CONTRIBUTING.md](CONTRIBUTING.md) · [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)
- **Security:** See [SECURITY.md](SECURITY.md).
- **License:** Not yet selected; all rights reserved until a license file is added.
- **Contact:** [@AlimIcten](https://github.com/AlimIcten)
