# LeadGuard — продуктовый демо-ролик

Remotion + React + TypeScript. 1920×1080, 60 fps, 170,6 с, русская озвучка и оригинальная музыка.

## Сборка

```bash
npm ci

# 1. Шрифт Inter (в репозитории, ставится в fontconfig — рендер берёт его оттуда)
mkdir -p ~/.local/share/fonts/leadguard
cp public/assets/Inter-*.ttf ~/.local/share/fonts/leadguard/
fc-cache -f

# 2. Озвучка и тайминг (нужен edge-tts и сеть; длительности измеряются ffprobe)
python3 scripts/build_timeline.py

# 3. Музыка (171 с, синтез локально, без сторонних сэмплов)
python3 scripts/make_music.py

# 4. Рендер
npm run render
```

Результат — `out/leadguard-demo.mp4`. На машине с 24 ГБ RAM полный рендер в один процесс может быть убит OOM: рендерите диапазонами `--frames=…`, затем склеивайте части `ffmpeg -f concat -c copy` и мультиплексируйте отдельную аудиодорожку (см. `out/chunks/`). Для проверки отдельных кадров:

```bash
node node_modules/@remotion/cli/remotion-cli.js still src/index.ts LeadGuardDemo out/still.png --frame=240
```

## Структура

- `scripts/voice.json` — тексты, голос `ru-RU-SvetlanaNeural`, rate `+6%`.
- `scripts/build_timeline.py` — TTS и `src/timeline.json`; кадры сцен считаются от реальной длины WAV.
- `src/Video.tsx` — сборка сцен, озвучки и музыки (ducking под голос).
- `src/scenes/` — 10 сцен: intro, problem, value, flow, timeout, ui, alerts, infra, bi, outro.
- `public/assets/` — реальные скриншоты и клип панели (из записи вырезаны участки с ресайзом окна), шрифт Inter. В кадрах только синтетические демо-данные стенда.
- `public/audio/` — WAV озвучек; `music.wav` генерируется скриптом и не версионируется.

## Границы

Ролик не заявляет HA, WAF, пентест, Monium, managed PostgreSQL, полный API amoCRM или автоматическое обновление DataLens. Подробности и честные ограничения — в `../docs/demo.md`.
