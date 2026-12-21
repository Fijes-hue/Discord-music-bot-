import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import discord
import youtube
from main import bot
from player import Player, Track


class Tests(unittest.IsolatedAsyncioTestCase):
    def test_links(self):
        for link in ('youtu.be/ABCDEFGHIJK?t=10', 'music.youtube.com/watch?v=ABCDEFGHIJK&list=x',
                     'www.youtube.com/shorts/ABCDEFGHIJK', 'm.youtube.com/watch?v=ABCDEFGHIJK'):
            self.assertEqual(youtube.canonical_url('https://' + link),
                             'https://www.youtube.com/watch?v=ABCDEFGHIJK')
        for link in ('https://other.com/watch?v=ABCDEFGHIJK', 'https://youtube.com/playlist?list=x',
                     'https://youtu.be/xxx', 'file:///test'):
            with self.assertRaises(ValueError):
                youtube.canonical_url(link)

    def test_commands(self):
        self.assertEqual({cmd.name for cmd in bot.tree.get_commands()},
                         set('play pause resume skip stop volume queue nowplaying loop leave'.split()))

    async def asyncSetUp(self):
        channel = Mock(spec=discord.VoiceChannel)
        self.voice = Mock(channel=channel, disconnect=AsyncMock())
        self.voice.is_paused.return_value = False
        self.voice._connection = SimpleNamespace(dave_protocol_version=0, can_encrypt=False)
        self.user = SimpleNamespace(voice=SimpleNamespace(channel=channel))
        self.p = Player(SimpleNamespace(voice_client=self.voice))
        text = AsyncMock()
        text.send.return_value.embeds = [discord.Embed()]
        self.first = Track('https://youtu.be/ABCDEFGHIJK', 'One', '1:00', None, 1, text)
        self.second = Track('https://youtu.be/ABCDEFGHIJL', 'Two', '2:00', None, 2, text)

    async def asyncTearDown(self):
        await self.p.leave()

    @patch('youtube.source')
    async def test_queue(self, source):
        p = self.p
        await p.enqueue(self.user, self.first)
        await p.enqueue(self.user, self.second)
        await asyncio.sleep(0)
        self.assertEqual(len(p.panel.children), 6)
        self.assertIn('Two', p.listing())
        await p.control(self.user, 'volume', 25)
        self.assertEqual(self.voice.source.volume, 0.25)
        await p.control(self.user, 'pause')
        self.voice.pause.assert_called_once()
        self.voice.is_paused.return_value = True
        await p.control(self.user, 'resume')
        self.voice.resume.assert_called_once()
        await p.control(self.user, 'loop')
        task = p.task
        self.voice.play.call_args.kwargs['after'](None)
        await asyncio.wait_for(task, 1)
        self.assertIs(p.current, self.first)
        await p.control(self.user, 'skip')
        self.assertIs(p.current, self.second)
        self.assertFalse(p.loop)
        async with asyncio.timeout(2):
            while not p.panel:
                await asyncio.sleep(0.01)
        source.assert_called_with('https://youtu.be/ABCDEFGHIJL', 25)
        await p.control(self.user, 'stop')
        self.assertIsNone(p.current)
        self.assertFalse(p.queue)
        p.schedule_leave(0)
        await p.timer
        self.voice.disconnect.assert_awaited_once()

    async def test_other_channel(self):
        self.user.voice.channel = Mock(spec=discord.VoiceChannel)
        with self.assertRaises(ValueError):
            await self.p.control(self.user, 'leave')
