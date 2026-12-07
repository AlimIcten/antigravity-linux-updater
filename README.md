# Antigravity Linux Auto-Updater

Google Antigravity Linux `.tar.gz` kurulumu (`/home/alim/Antigravity-x64`) için günde bir kez otomatik güncelleme kontrolü yapan ve güvenli şekilde üstüne kuran araç.

## Özellikler

- Harici Python paketi gerektirmez (sadece Python 3 standart kütüphanesi).
- Kurulu sürümü `resources/app.asar` içinden doğrudan okur.
- Resmi `https://antigravity.google/download` sayfasından güncel `linux-x64/Antigravity.tar.gz` bağlantısını otomatik çözer.
- Uygulama o sırada çalışıyorsa (`/proc/*/exe` kontrolü) dosyalara dokunmaz, masaüstü bildirimi (`notify-send`) gönderip bir sonraki kontrole bırakır.
- İndirme ve açma işlemini aynı dosya sisteminde geçici dizinde doğrular, ardından atomik dizin değişimi (`.bak` + hata durumunda otomatik geri alma) uygular.
- `systemd --user` günlük kalıcı zamanlayıcı (`OnCalendar=daily`, `Persistent=true`) ile `sudo` gerektirmeden çalışır.

## Kurulum

```bash
./install.sh
```

Farklı bir kurulum dizini kullanıyorsanız:

```bash
./install.sh --install-dir /yol/Antigravity-x64
```

## Manuel Kullanım

```bash
# Sadece yeni sürüm var mı diye kontrol et
antigravity-updater --check

# İndirme veya değişiklik yapmadan ne yapacağını gör
antigravity-updater --dry-run

# Hemen kontrol et ve güncelleme varsa kur
antigravity-updater

# Aynı sürümü zorla yeniden kur
antigravity-updater --force

# Masaüstü bildirimlerini kapat
antigravity-updater --no-notify
```

## Durum ve Loglar

```bash
# Zamanlayıcı durumunu ve sonraki çalışma saatini gör
systemctl --user list-timers antigravity-updater.timer

# Güncelleme loglarını incele
journalctl --user -u antigravity-updater.service -n 50 --no-pager
```

## Kaldırma

Kurulu Antigravity uygulamanıza dokunmadan sadece güncelleyiciyi ve zamanlayıcıyı kaldırır:

```bash
./uninstall.sh
```

## Testler

```bash
python3 -m unittest tests/test_antigravity_updater.py -v
```
