import asyncio
import logging
from collections import deque
from dataclasses import dataclass

import discord

import youtube

log = logging.getLogger(__name__)


@dataclass
class Track:
    url: str
    title: str
    duration: str
    thumbnail: str | None
    user: int
    channel: discord.abc.Messageable

    @classmethod
    def create(cls, url, info, interaction):
        return cls(url, info['title'][:160], info.get('duration_string') or 'Эфир',
                   info.get('thumbnail'), interaction.user.id, interaction.channel)

    def link(self):
        return f'[{discord.utils.escape_markdown(self.title)}]({self.url})'


class Player:
    def __init__(self, guild):
        self.guild = guild
        self.lock = asyncio.Lock()
        self.queue = deque()
        self.volume = 50
        self.loop = False
        self.current = self.task = self.timer = self.panel = None

    @property
    def voice(self):
        return self.guild.voice_client

    def check(self, user):
        channel = user.voice and user.voice.channel
        if not isinstance(channel, discord.VoiceChannel):
            raise ValueError('Сначала зайди в обычный голосовой канал.')
        if self.voice and self.voice.channel != channel:
            raise ValueError('Зайди в тот же голосовой канал, что и бот.')
        return channel

    async def enqueue(self, user, track):
        async with self.lock:
            channel = self.check(user)
            if not self.voice:
                await channel.connect(self_deaf=False, self_mute=False, timeout=20)
            if not user.voice or user.voice.channel != channel:
                self.schedule_leave(300)
                raise ValueError('Ты вышел из канала во время подключения.')
            if self.current:
                self.queue.append(track)
                return f'В очереди под №{len(self.queue)}: {track.link()}'
            self.start(track)
            return 'Запускаю воспроизведение.'

    def start(self, track):
        if self.timer:
            self.timer.cancel()
            self.timer = None
        self.current = track
        self.task = asyncio.create_task(self.play(track))

    async def play(self, track):
        try:
            voice = self.voice

            if not voice or not voice.is_connected():
                raise RuntimeError('Нет подключения к Discord')

            connection = voice._connection

            # DAVE: дожидаемся готовности шифрования, но не блокируем запуск
            # воспроизведения — иначе бот «зависает» на треке без звука.
            if connection.dave_protocol_version > 0 and not connection.can_encrypt:
                for _ in range(10):
                    if connection.can_encrypt or not voice.is_connected():
                        break
                    await asyncio.sleep(0.5)

            log.info('Воспроизведение %s (DAVE ready: %s)', track.url, connection.can_encrypt)

            loop = asyncio.get_running_loop()
            done = loop.create_future()

            def finish(error):
                if not done.done():
                    done.set_result(error)

            def after(error):
                try:
                    loop.call_soon_threadsafe(finish, error)
                except RuntimeError:
                    pass

            audio = youtube.source(track.url, self.volume)
            try:
                self.voice.play(audio, after=after)
            except Exception:
                audio.cleanup()
                raise
            view = Controls(self)
            self.panel = view
            try:
                view.message = await track.channel.send(embed=self.embed(), view=view)
            except discord.HTTPException:
                log.warning('Не удалось отправить панель управления')

            error = await done
            if error:
                raise error
            self.advance(repeat=self.loop)
        except Exception:
            log.exception('Ошибка воспроизведения %s', track.url)
            try:
                await track.channel.send(f'Не удалось воспроизвести {track.link()}.')
            except discord.HTTPException:
                pass
            self.advance()

    def advance(self, *, repeat=False, leave=False):
        if self.task and self.task != asyncio.current_task():
            self.task.cancel()
        if self.voice:
            self.voice.stop()
        if self.panel:
            self.panel.stop()
            asyncio.create_task(self.panel.retire())
        previous = self.current
        self.current = self.task = self.panel = None
        if repeat:
            self.start(previous)
            return
        self.loop = False
        if self.queue:
            self.start(self.queue.popleft())
        elif not leave:
            self.schedule_leave(300)

    def schedule_leave(self, seconds):
        if self.timer:
            self.timer.cancel()
        self.timer = asyncio.create_task(self.idle(seconds))

    async def idle(self, seconds):
        await asyncio.sleep(seconds)
        async with self.lock:
            if self.timer is asyncio.current_task():
                await self.leave()

    async def leave(self):
        if self.timer and self.timer != asyncio.current_task():
            self.timer.cancel()
        self.timer = None
        self.queue.clear()
        self.advance(leave=True)
        if self.voice:
            await self.voice.disconnect(force=True)

    def embed(self):
        t = self.current
        if not t:
            raise ValueError('Сейчас ничего не играет.')
        status = '⏸ Пауза' if self.voice.is_paused() else '🎵 Сейчас играет'
        e = discord.Embed(title=status, description=t.link(), color=0x5865F2)
        if t.thumbnail:
            e.set_thumbnail(url=t.thumbnail)
        e.add_field(name='Добавил', value=f'<@{t.user}>')
        e.add_field(name='Длительность', value=t.duration)
        e.add_field(name='Громкость', value=f'{self.volume}%')
        e.set_footer(text=f'В очереди: {len(self.queue)} • Повтор: {"вкл" if self.loop else "выкл"}')
        return e

    def listing(self):
        if not self.current:
            return 'Очередь пуста.'
        lines = [f'Сейчас: {self.current.link()}']
        for i, track in enumerate(self.queue, 1):
            line = f'{i}. {track.link()} · {track.duration}'
            if sum(map(len, lines)) + len(line) > 1850:
                lines.append(f'И ещё {len(self.queue) - i + 1}…')
                break
            lines.append(line)
        return '\n'.join(lines)

    async def control(self, user, action, value=None, panel=None):
        async with self.lock:
            self.check(user)
            if panel and panel is not self.panel:
                raise ValueError('Эта панель уже устарела.')
            if action == 'leave':
                await self.leave()
                return 'Отключился.'
            if action in ('volume', '+', '-'):
                delta = 10 if action == '+' else -10
                self.volume = value if value is not None else max(0, min(100, self.volume + delta))
                if self.voice and self.voice.source:
                    self.voice.source.volume = self.volume / 100
                return f'Громкость: {self.volume}%.'
            if not self.current:
                raise ValueError('Сейчас ничего не играет.')
            if action == 'stop':
                self.queue.clear()
                self.advance()
                return 'Воспроизведение остановлено, очередь очищена.'
            if action == 'skip':
                self.advance()
                return 'Трек пропущен.'
            if action == 'loop':
                self.loop = not self.loop
                return 'Повтор включён.' if self.loop else 'Повтор выключен.'
            if action == 'toggle':
                action = 'resume' if self.voice.is_paused() else 'pause'
            if action == 'pause' and self.voice.is_playing():
                self.voice.pause()
                return 'Пауза.'
            if action == 'resume' and self.voice.is_paused():
                self.voice.resume()
                return 'Продолжаю.'
            raise ValueError('Сейчас это действие недоступно.')

    async def refresh(self):
        panel = self.panel
        if panel and panel.message:
            try:
                await panel.message.edit(embed=self.embed())
            except discord.HTTPException:
                log.warning('Не удалось обновить панель')


class Controls(discord.ui.View):
    def __init__(self, player):
        super().__init__(timeout=None)
        self.player = player
        self.message = None
        for action, emoji in [('toggle', '⏯️'), ('skip', '⏭️'), ('stop', '⏹️'),
                              ('loop', '🔁'), ('-', '🔉'), ('+', '🔊')]:
            button = discord.ui.Button(emoji=emoji, row=int(action in ('-', '+')))

            async def click(interaction, command=action):
                await interaction.response.defer(ephemeral=True, thinking=True)
                try:
                    result = await player.control(interaction.user, command, panel=self)
                except ValueError as exc:
                    result = str(exc)
                await interaction.followup.send(result, ephemeral=True)
                await player.refresh()

            button.callback = click
            self.add_item(button)

    async def retire(self):
        if self.message:
            try:
                if not self.message.embeds:
                    return
                embed = self.message.embeds[0]
                embed.title = 'Воспроизведение завершено'
                await self.message.edit(embed=embed, view=None)
            except discord.HTTPException:
                pass
