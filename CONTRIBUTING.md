# Katkı Rehberi / Contributing

Katkıda bulunmak istediğiniz için teşekkürler! Lütfen [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) kurallarına uyun.

```bash
python3 -m compileall -q antigravity_updater.py tests
python3 -m unittest tests/test_antigravity_updater.py -v
```

- `main` dalından yeni dal açın (`feat/...`, `fix/...`, `docs/...`).
- Harici Python bağımlılığı eklemeyin (proje yalnızca standart kütüphane kullanır).
