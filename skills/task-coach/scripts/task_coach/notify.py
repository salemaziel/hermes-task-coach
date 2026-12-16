"""Optional one-way notifications after primary acceptance."""
from datetime import datetime, timedelta
import json
import os
import re
import subprocess
import sys
import tempfile
from urllib import request, parse
from zoneinfo import ZoneInfo


def validate(config):
    fields = {'server', 'topic', 'token_env', 'click_url', 'min_overdue_minutes', 'max_per_day'}
    if not isinstance(config, dict) or set(config) != fields:
        raise ValueError('invalid ntfy settings')
    server, topic, token, click = (config[k] for k in ('server', 'topic', 'token_env', 'click_url'))
    minutes, limit = config['min_overdue_minutes'], config['max_per_day']
    if not all(isinstance(v, str) for v in (server, topic, click)):
        raise ValueError('invalid ntfy destination')
    url = parse.urlsplit(server)
    if (url.scheme != 'https' or not url.hostname or url.username is not None
            or url.query or url.fragment or url.port == 0 or re.search(r'[\s\\]', server)
            or not re.fullmatch(r'[A-Za-z0-9_-]+', topic)
            or not re.fullmatch(r'[A-Za-z][A-Za-z0-9+.-]*://[^\s,;]*', click)
            or (token is not None and (not isinstance(token, str) or not re.fullmatch(r'[A-Za-z_]\w*', token)))
            or type(minutes) is not int or minutes < 0 or type(limit) is not int or limit < 1):
        raise ValueError('configure an HTTPS server, topic, click URL and valid limits')


def add_parser(operations):
    parser = operations.add_parser('configure-ntfy', help='Set optional one-way nudges')
    parser.add_argument('--disable', action='store_true')
    parser.add_argument('--server', default='https://ntfy.viadelweb.cloud')
    parser.add_argument('--topic')
    parser.add_argument('--token-env')
    parser.add_argument('--click-url')
    parser.add_argument('--min-overdue-minutes', type=int, default=60)
    parser.add_argument('--max-per-day', type=int, default=1)


def configure(driver, args):
    with driver.transaction(require_setup=True) as state:
        if args.disable:
            state.pop('notify', None)
            return dict(enabled=False)
        if not state['route']:
            raise ValueError('configure a route first')
        state['notify'] = dict(server=args.server.rstrip('/'), topic=args.topic,
            token_env=args.token_env, click_url=args.click_url,
            min_overdue_minutes=args.min_overdue_minutes, max_per_day=args.max_per_day)
        validate(state['notify'])
        return dict(enabled=True, notify=state['notify'])


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def nudge(driver, row):
    from .coaching import instant
    zone = ZoneInfo(driver.coach.config()['timezone'])
    now = instant(row['receipt']['delivered_at'])
    task = row['task']
    with driver.transaction() as state:
        config = state.get('notify')
        if not config or state['route'] != row['route']:
            return
        if task['priority'] != 'high':
            due = task['due']
            if not due:
                return
            when = datetime.fromisoformat(due)
            if len(due) == 10:
                when = when.replace(tzinfo=zone)
            if now - instant(when) < timedelta(minutes=config['min_overdue_minutes']):
                return
        day = now.astimezone(zone).date().isoformat()
        # Reserve before network I/O so concurrent deliveries share the same cap.
        if sum(item.get('nudge_day') == day for item in state['outbox'].values()) >= config['max_per_day']:
            return
        state['outbox'][row['token']]['nudge_day'] = day
    launch(config, ' '.join(task['title'].split())[:200])


def launch(config, title):
    # A CLI daemon thread would die on exit. Keep private data off argv and
    # detach every standard stream so callers can collect their output at once.
    with tempfile.TemporaryFile() as payload:
        payload.write(json.dumps([config, title]).encode())
        payload.seek(0)
        subprocess.Popen([sys.executable, '-I', '-B', os.path.abspath(__file__)],
                         stdin=payload, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)


def deliver(config, title):
    validate(config)
    click = config['click_url']
    headers = {'X-Title': 'Task coach', 'X-Tags': 'hourglass', 'X-Priority': 'default',
               'X-Click': click, 'X-Actions': 'view, Open, ' + click}
    if config['token_env']:
        headers['Authorization'] = 'Bearer ' + os.environ[config['token_env']]
    body = title + '\nOpen your check-in to reply.'
    post = request.Request(config['server'] + '/' + config['topic'], body.encode(), headers)
    with request.build_opener(NoRedirect()).open(post, timeout=10):
        pass


if __name__ == '__main__':
    try:
        deliver(*json.load(sys.stdin))
    except Exception:
        import syslog
        syslog.syslog(syslog.LOG_WARNING, 'Task coach: optional ntfy nudge failed')
        sys.exit(1)
