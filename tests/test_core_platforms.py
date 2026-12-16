"""No live transports."""
from pathlib import Path
import unittest
import json
import subprocess
import test_core_driver as legacy
from unittest.mock import patch
import test_core_local_first as fixtures
from task_coach import platforms, notify
from task_coach.driver import Driver


def route(platform, chat):
    return dict(binding=dict(fixtures.BINDING, chat=chat), platform=platform,
                destination=platform + ':' + chat, channel_id=chat, bot_id='hermes')


class Routes(unittest.TestCase):
    setUp = fixtures.LocalFirstTest.setUp
    cli = fixtures.LocalFirstTest.cli

    def test_validation(self):
        for chat in ('+15551234567', 'group:abc=='):
            Driver.validate_route(route('signal', chat))
        for platform, chat in [('phone', 'other'), ('signal', 'group:'), ('signal', '123'), ('ntfy', 'topic')]:
            with self.assertRaises(ValueError):
                Driver.validate_route(route(platform, chat))
        for platform in ('discord', 'signal', 'phone'):
            self.assertEqual(platforms.compare_ids(dict(platform=platform), '9', '10'),
                             None if platform == 'phone' else -1)

    def send(self, platform, chat, mid, nudges=False):
        driver = Driver(self.data)
        target = route(platform, chat)
        driver.configure(target, confirm=True)
        if nudges:
            self.cli('update', '1', '--priority', 'high')
            self.cli('runtime', 'configure-ntfy', '--topic', 'test', '--click-url', 'sgnl://')
        with self.assertRaisesRegex(ValueError, 'not available'):
            driver.history_preference(enabled=True, route=target, confirm=True)
        driver.preflight(now='2030-01-07T08:00:00Z')
        event = driver.coach.status()['episode']['events'][0]
        draft = driver.draft(event['token'], 'Start?', now=event['slot'])
        fake = Path(self.temp.name) / 'hermes'
        argv = ['send', '--json', '--to', target['destination'], '--', draft['body']]
        fake.write_text(f'#!/usr/bin/env python3\nimport sys,json\nassert sys.argv[1:] == {argv!r}\nprint(json.dumps(dict(success=True,message_id={mid!r})))\n')
        fake.chmod(0o700)
        result = driver.dispatch(event['token'], draft['fence'], hermes=str(fake), now=event['slot'])
        self.assertEqual(result['state'], 'accepted')
        self.assertIn('Quote-reply', draft['body'])
        if mid:
            context = driver.context(target['binding'], reply_to_message_id=str(mid))
            self.assertEqual(context['event_token'], event['token'])
        else:
            self.assertTrue(result['receipt']['message_id'].startswith('synthetic-'))
        return driver, result

    def test_phone(self):
        self.send('phone', 'phone', 'opaque-id')

    def test_missing(self):
        self.send('signal', '+15551234567', None)

    @patch('task_coach.notify.request.build_opener')
    @patch('task_coach.notify.launch')
    def test_signal_and_nudge(self, launch, opener):
        driver, row = self.send('signal', '+15551234567', 1780000000000)
        self.cli('runtime', 'configure-ntfy', '--topic', 'test', '--click-url', 'sgnl://')
        notify.nudge(driver, row)
        launch.assert_not_called()
        row['task']['due'] = '2029-12-31'
        notify.nudge(driver, row)
        row['task']['priority'] = 'high'
        notify.nudge(driver, row)
        launch.assert_called_once()
        notify.deliver(*launch.call_args.args)
        send = opener.return_value.open
        send.assert_called_once()
        post = send.call_args.args[0]
        self.assertEqual(post.headers['X-actions'], 'view, Open, sgnl://')
        self.assertNotIn(b'Start?', post.data)


    @patch('task_coach.notify.launch', side_effect=OSError)
    def test_failed_nudge_preserves_acceptance(self, launch):
        driver, row = self.send('phone', 'phone', 'opaque', nudges=True)
        launch.assert_called_once()
        self.assertEqual(driver.status()['outbox'][row['token']]['state'], 'accepted')

    def legacy_send(self, platform, chat):
        driver = Driver(self.data)
        target = route(platform, chat)
        legacy.persist_legacy_runtime(driver, binding=target['binding'])
        driver.configure(target, confirm=True)
        event = driver.coach.status()['episode']['events'][0]
        draft = driver.draft(event['token'], 'Test', now=event['slot'])
        row = driver.dispatch(event['token'], draft['fence'],
                              hermes=fixtures.LocalFirstTest.sender(self), now=event['slot'])
        self.assertEqual(row['state'], 'accepted')
        self.assertNotEqual(driver.preflight(now=event['slot']).get('reason'), 'unconfirmed-delivery')

    def test_legacy_phone(self):
        self.legacy_send('phone', 'phone')

    def test_legacy_signal(self):
        self.legacy_send('signal', '+15551234567')

    def test_saved_config(self):
        driver = Driver(self.data)
        driver.configure(route('phone', 'phone'), confirm=True)
        self.cli('runtime', 'configure-ntfy', '--topic', 'test', '--click-url', 'sgnl://')
        state = driver.status()
        for change in (dict(server='http://example.org'), dict(max_per_day=True),
                       dict(min_overdue_minutes=-1), dict(topic='../other'), dict(token_env='bad name'),
                       dict(click_url='bad'), dict(unexpected=True)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                Driver.validate_state(dict(state, notify=dict(state['notify'], **change)))

    @patch('task_coach.notify.subprocess.Popen')
    def test_detached_worker(self, spawn):
        def inspect(argv, **kwargs):
            self.assertTrue(kwargs['start_new_session'])
            self.assertEqual(kwargs['stdout'], subprocess.DEVNULL)
            self.assertEqual(kwargs['stderr'], subprocess.DEVNULL)
            self.assertNotIn('private title', argv)
            self.assertEqual(json.load(kwargs['stdin']), [{}, 'private title'])
        spawn.side_effect = inspect
        notify.launch({}, 'private title')
        spawn.assert_called_once()
