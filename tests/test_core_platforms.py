"""No live transports."""
from pathlib import Path
import unittest
import json
import subprocess
import multiprocessing
import socket
import sqlite3
import threading
import test_core_driver as legacy
from unittest.mock import patch
import test_core_local_first as fixtures
from task_coach import platforms, notify
from task_coach.driver import Driver


def route(platform, chat):
    return dict(binding=dict(fixtures.BINDING, chat=chat), platform=platform,
                destination=platform + ':' + chat, channel_id=chat, bot_id='hermes')


def concurrent_nudge(directory, row, barrier, count):
    def record(*args):
        with count.get_lock():
            count.value += 1
    with patch.object(notify, 'launch', record):
        barrier.wait(timeout=20)
        notify.nudge(Driver(directory), row)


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
            self.cli('runtime', 'configure-ntfy', '--server', 'https://ntfy.example.org', '--topic', 'test', '--click-url', 'sgnl://')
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
        self.assertIn('Reply and mention the task.', draft['body'])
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
        self.cli('runtime', 'configure-ntfy', '--server', 'https://ntfy.example.org', '--topic', 'test', '--click-url', 'sgnl://')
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
        self.cli('runtime', 'configure-ntfy', '--server', 'https://ntfy.example.org', '--topic', 'test', '--click-url', 'sgnl://')
        state = driver.status()
        for change in (dict(server='http://example.org'), dict(max_per_day=True),
                       dict(min_overdue_minutes=-1), dict(topic='../other'), dict(token_env='bad name'),
                       dict(token_env='OTHER_SECRET'), dict(token_env='NTFY_é'),
                       dict(server='https://ntfy.example/日'), dict(click_url='sgnl://日'),
                       dict(click_url='sgnl://\x00'), dict(click_url='bad'), dict(unexpected=True)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                Driver.validate_state(dict(state, notify=dict(state['notify'], **change)))

    @patch('task_coach.notify.subprocess.Popen')
    def test_detached_worker(self, spawn):
        def inspect(argv, **kwargs):
            self.assertTrue(kwargs['start_new_session'])
            self.assertEqual(kwargs['stdout'], subprocess.DEVNULL)
            self.assertEqual(kwargs['stderr'], subprocess.DEVNULL)
            self.assertNotIn('private title', argv)
            self.assertEqual(json.load(kwargs['stdin']), [config, 'private title'])
        spawn.side_effect = inspect
        config = dict(server='https://ntfy.example.org', topic='tasks', click_url='sgnl://',
                      token_env='NTFY_TOKEN', min_overdue_minutes=60, max_per_day=1)
        with patch.dict('os.environ', dict(NTFY_TOKEN='chosen', NTFY_OTHER='private',
                         DISCORD_TOKEN='unrelated', SSL_CERT_FILE='/test/ca.pem'), clear=True):
            notify.launch(config, 'private title')
            self.assertEqual(spawn.call_args.kwargs['env'],
                             {'NTFY_TOKEN': 'chosen', 'SSL_CERT_FILE': '/test/ca.pem'})
            config['token_env'] = None
            notify.launch(config, 'private title')
            self.assertEqual(spawn.call_args.kwargs['env'], {'SSL_CERT_FILE': '/test/ca.pem'})
            config['token_env'] = 'DISCORD_TOKEN'
            with self.assertRaises(ValueError):
                notify.launch(config, 'private title')
            self.assertEqual(spawn.call_count, 2)

    def test_explicit_server_required_except_disable(self):
        driver = Driver(self.data)
        driver.configure(route('phone', 'phone'), confirm=True)
        with self.assertRaises(SystemExit):
            self.cli('runtime', 'configure-ntfy', '--topic', 'test', '--click-url', 'sgnl://')
        self.assertNotIn('notify', driver.status())
        self.cli('runtime', 'configure-ntfy', '--disable')

    @patch('task_coach.notify.launch')
    def test_old_default_and_missing_token_do_not_spend_quota(self, launch):
        driver, row = self.send('phone', 'phone', 'test-id')
        row['task']['priority'] = 'high'
        self.cli('runtime', 'configure-ntfy', '--server', 'https://ntfy.viadelweb.cloud',
                 '--topic', 'test', '--click-url', 'sgnl://')
        with driver.transaction() as state:
            del state['notify']['explicit_server']
        notify.nudge(driver, row)
        self.cli('runtime', 'configure-ntfy', '--server', 'https://ntfy.example.org',
                 '--topic', 'test', '--click-url', 'sgnl://', '--token-env', 'NTFY_TEST_TOKEN')
        with patch.dict('os.environ', {}, clear=True) as env:
            notify.nudge(driver, row)
            for token in (' ', 'a\nb', 'a b', 'aé', 'a\x01'):
                env['NTFY_TEST_TOKEN'] = token
                notify.nudge(driver, row)
            launch.assert_not_called()
            self.assertNotIn('nudge_day', driver.status()['outbox'][row['token']])
            env['NTFY_TEST_TOKEN'] = 'available\n'
            notify.nudge(driver, row)
            launch.assert_called_once()
            with patch('task_coach.notify.request.build_opener') as opener:
                notify.deliver(*launch.call_args.args)
                post = opener.return_value.open.call_args.args[0]
                self.assertEqual(post.headers['Authorization'], 'Bearer available')

    @patch('task_coach.notify.launch')
    def test_date_only_overdue_after_local_day_and_grace(self, launch):
        driver, row = self.send('phone', 'phone', 'test-id')
        self.cli('runtime', 'configure-ntfy', '--server', 'https://ntfy.example.org',
                 '--topic', 'test', '--click-url', 'sgnl://')
        row['task']['due'] = '2030-01-07'
        with patch.object(driver.coach, 'config', return_value={'timezone': 'America/Los_Angeles'}):
            for hour in ('07:59', '08:59', '09:00'):
                row['receipt']['delivered_at'] = '2030-01-08T' + hour + ':00Z'
                notify.nudge(driver, row)
                self.assertEqual(launch.call_count, int(hour == '09:00'))

    @patch('task_coach.notify.launch')
    def test_event_reserved_only_once_even_with_spare_quota(self, launch):
        driver, row = self.send('phone', 'phone', 'one')
        self.cli('runtime', 'configure-ntfy', '--server', 'https://ntfy.example.org',
                 '--topic', 'test', '--click-url', 'sgnl://', '--max-per-day', '2')
        row['task']['priority'] = 'high'
        notify.nudge(driver, row)
        notify.nudge(driver, row)
        launch.assert_called_once()

    def test_empty_outbox_plan_then_phone_without_id(self):
        driver = Driver(self.data)
        def plan():
            return driver.native_plan('/fictional/profile', python='/usr/bin/python3',
                helper='/fictional/helper.py', hermes='/fictional/hermes')
        expected = plan()
        outbox = self.data / 'outbox.sqlite3'
        outbox.touch(mode=0o600)
        self.assertEqual(plan(), expected)
        self.assertEqual(outbox.stat().st_size, 0)
        _, row = self.send('phone', 'phone', None)
        self.assertNotIn('Quote-reply', row['body'])
        self.assertIn('only when the relay returned a native message ID', plan()['inbound_instruction'])

    def test_upgrade_invalid_ntfy_preserves_primary_runtime(self):
        driver, _ = self.send('phone', 'phone', 'existing-id')
        original = driver.status()
        for change, command in [(dict(token_env='OLD_TOKEN'), ('status',)),
                                (dict(click_url='sgnl://日'), ('configure-ntfy', '--disable'))]:
            config = dict(server='https://ntfy.example.org', topic='test', token_env=None,
                          click_url='sgnl://', min_overdue_minutes=60, max_per_day=1)
            config.update(change)
            with sqlite3.connect(self.data / 'outbox.sqlite3') as db:
                db.execute('UPDATE runtime SET value=?', (json.dumps(dict(original, notify=config)),))
            with self.assertLogs(level='WARNING'), driver.transaction(readonly=True, adopt=False) as state:
                self.assertEqual(state, original)
            with self.assertLogs(level='WARNING') as logs:
                result = self.cli('runtime', *command)
            self.assertIn('ntfy', ' '.join(logs.output))
            self.assertEqual(result, original if command == ('status',) else {'enabled': False})
            with sqlite3.connect(self.data / 'outbox.sqlite3') as db:
                self.assertEqual(json.loads(db.execute('SELECT value FROM runtime').fetchone()[0]), original)

    def test_ntfy_recovery_does_not_mask_corrupt_outbox(self):
        driver = Driver(self.data)
        driver.configure(route('phone', 'phone'), confirm=True)
        corrupt = dict(driver.status(), notify={}, outbox='invalid')
        with sqlite3.connect(self.data / 'outbox.sqlite3') as db:
            db.execute('UPDATE runtime SET value=?', (json.dumps(corrupt),))
        with self.assertLogs(level='WARNING'), self.assertRaises(ValueError):
            driver.status()

    def test_concurrent_nudges_reserve_one_attempt(self):
        driver, row = self.send('phone', 'phone', 'concurrent')
        row['task']['priority'] = 'high'
        self.cli('runtime', 'configure-ntfy', '--server', 'https://ntfy.example.org',
                 '--topic', 'test', '--click-url', 'sgnl://', '--max-per-day', '2')
        ctx = multiprocessing.get_context('spawn')
        barrier, count = ctx.Barrier(2), ctx.Value('i', 0)
        children = [ctx.Process(target=concurrent_nudge, args=(self.data, row, barrier, count))
                    for _ in range(2)]
        try:
            for child in children:
                child.start()
            for child in children:
                child.join(30)
                self.assertEqual(child.exitcode, 0)
        finally:
            for child in children:
                if child.is_alive():
                    child.terminate()
                    child.join()
        self.assertEqual(count.value, 1)
        self.assertIn('nudge_day', driver.status()['outbox'][row['token']])

    def test_validate_state_rejects_history_consent_on_non_discord(self):
        for platform, chat in (('signal', '+15551234567'), ('phone', 'phone')):
            target = route(platform, chat)
            base = dict(route=target, outbox={}, local_first=dict(after_day=None), smart_snooze_enabled=False)
            Driver.validate_state(dict(base, history_consent=dict(enabled=False, route=target, generation='g1')))
            with self.subTest(platform=platform), self.assertRaises(ValueError):
                Driver.validate_state(dict(base, history_consent=dict(enabled=True, route=target, generation='g1')))

    def test_detached_worker_real_subprocess(self):
        connected = threading.Event()
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(('127.0.0.1', 0))
            listener.listen(1)
            listener.settimeout(10)
            port = listener.getsockname()[1]

            def accept_once():
                try:
                    conn, _ = listener.accept()
                except OSError:
                    return
                with conn:
                    connected.set()

            server = threading.Thread(target=accept_once, daemon=True)
            server.start()
            config = dict(server=f'https://127.0.0.1:{port}', topic='tasks', click_url='sgnl://',
                          token_env='NTFY_TOKEN', min_overdue_minutes=60, max_per_day=1)
            children = []
            real_popen = subprocess.Popen

            def capture(*args, **kwargs):
                proc = real_popen(*args, **kwargs)
                children.append(proc)
                return proc

            with patch.dict('os.environ', {'NTFY_TOKEN': 'secret-token'}, clear=True), \
                 patch('task_coach.notify.subprocess.Popen', side_effect=capture):
                notify.launch(config, 'private title')
            self.assertEqual(len(children), 1)
            self.assertEqual(children[0].wait(timeout=10), 1)
            server.join(timeout=5)
            self.assertTrue(connected.is_set())
