import re
import shutil
from urllib.parse import parse_qs, urlsplit

import discord
import imageio_ffmpeg
from yt_dlp import YoutubeDL


def canonical_url(link: str) -> str:
    parsed = urlsplit(link.strip().strip('<>'))
    host = parsed.netloc.lower().removeprefix('www.')
    path = parsed.path.strip('/')
    video = ''
    if host == 'youtu.be':
        video = path
    elif host in ('youtube.com', 'music.youtube.com', 'm.youtube.com'):
        if path == 'watch':
            video = parse_qs(parsed.query).get('v', [''])[0]
        elif path.startswith(('shorts/', 'embed/', 'live/')):
            video = path.split('/', 1)[1]
    if parsed.scheme not in ('http', 'https') or not re.fullmatch(r'[\w-]{11}', video, re.ASCII):
        raise ValueError('Нужна ссылка на одно видео YouTube.')
    return 'https://www.youtube.com/watch?v=' + video


def extract(url: str) -> dict:
    options = {
        'format': 'bestaudio[protocol=https]/best[protocol=https]/bestaudio/best',
        'quiet': True, 'no_warnings': True, 'noplaylist': True,
        'socket_timeout': 12, 'retries': 2, 'extractor_retries': 2,
        'cachedir': False,
    }
    with YoutubeDL(options) as ydl:
        return ydl.extract_info(url, download=False)


class Audio(discord.PCMVolumeTransformer):
    received = False

    def read(self):
        frame = super().read()
        if not frame and not self.received:
            raise RuntimeError('FFmpeg не получил аудио')
        self.received = True
        return frame


def source(stream: str, volume: int):
    ffmpeg = shutil.which('ffmpeg') or imageio_ffmpeg.get_ffmpeg_exe()
    pcm = discord.FFmpegPCMAudio(
        stream, executable=ffmpeg,
        before_options='-nostdin -rw_timeout 15000000 -reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5',
        options='-vn -loglevel error',
    )
    return Audio(pcm, volume=volume / 100)
