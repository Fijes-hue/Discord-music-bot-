import re
import shutil
import subprocess
import sys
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

    if parsed.scheme not in ('http', 'https') or not re.fullmatch(
        r'[\w-]{11}', video, re.ASCII
    ):
        raise ValueError('Нужна ссылка на одно видео YouTube.')

    return 'https://www.youtube.com/watch?v=' + video


def extract(url: str) -> dict:
    options = {
        'format': 'bestaudio/best',
        'quiet': True,
        'no_warnings': True,
        'noplaylist': True,
        'socket_timeout': 30,
        'retries': 3,
        'extractor_retries': 3,
        'source_address': '0.0.0.0',
        'cachedir': False,
    }

    with YoutubeDL(options) as ydl:
        return ydl.extract_info(url, download=False)


class Audio(discord.PCMVolumeTransformer):
    def __init__(self, pcm, process, volume):
        super().__init__(pcm, volume=volume / 100)
        self.process = process
        self.received = False

    def read(self):
        frame = super().read()

        if not frame and not self.received:
            raise RuntimeError('Не удалось получить аудио с YouTube')

        self.received = True
        return frame

    def cleanup(self):
        process = getattr(self, 'process', None)

        if process is not None:
            self.process = None

            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()

            if process.stdout:
                process.stdout.close()

        super().cleanup()


def source(url: str, volume: int):
    ffmpeg = shutil.which('ffmpeg') or imageio_ffmpeg.get_ffmpeg_exe()

    command = [
        sys.executable,
        '-m', 'yt_dlp',
        '--no-playlist',
        '--no-progress',
        '--quiet',
        '--force-ipv4',
        '--socket-timeout', '30',
        '--retries', '3',
        '--fragment-retries', '3',
        '-f', 'bestaudio[protocol=https]/bestaudio/best',
        '-o', '-',
        url,
    ]

    process = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stdin=subprocess.DEVNULL,
    )

    try:
        pcm = discord.FFmpegPCMAudio(
            process.stdout,
            executable=ffmpeg,
            pipe=True,
            before_options='-nostdin',
            options='-vn -loglevel error',
        )
    except Exception:
        process.kill()
        process.wait()
        process.stdout.close()
        raise

    return Audio(pcm, process, volume)