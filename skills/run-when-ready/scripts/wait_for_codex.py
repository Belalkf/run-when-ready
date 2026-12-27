#!/usr/bin/env python3
"""Wait for the signed-in Codex account to permit included usage."""

import argparse
import math
import shutil
import sys
import time

from quota_protocol import QuotaError, QuotaUnavailable, Server


def reserve(value):
    number = float(value)
    if not math.isfinite(number) or not 0 <= number < 100:
        raise argparse.ArgumentTypeError('Use a percentage from 0 to less than 100.')
    return number


def ready(result, floors):
    allowed = result.get('ordinaryUsageAllowed')
    if 'ordinaryUsageAllowed' in result and allowed is None:
        raise QuotaUnavailable('Codex cannot confirm included usage yet.')
    if allowed is not True and allowed is not False:
        raise QuotaError('Codex did not confirm whether included usage is allowed.')
    if not allowed:
        return False
    if not floors:
        return True
    buckets = result.get('rateLimitsByLimitId')
    snapshot = buckets.get('codex') if isinstance(buckets, dict) else None
    if snapshot is None:
        snapshot = result.get('rateLimits')
    if not isinstance(snapshot, dict) or snapshot.get('limitId') not in (None, 'codex'):
        raise QuotaError('Codex allowance is unavailable.')
    if snapshot.get('rateLimitReachedType') or snapshot.get('spendControlReached'):
        return False
    seen = {}
    for key in ('primary', 'secondary'):
        window = snapshot.get(key)
        if not isinstance(window, dict):
            continue
        minutes, used = window.get('windowDurationMins'), window.get('usedPercent')
        if minutes not in floors:
            continue
        if isinstance(used, bool) or not isinstance(used, (int, float)) or not math.isfinite(used) or not 0 <= used <= 100 or minutes in seen:
            raise QuotaError('Codex allowance values are invalid or conflicting.')
        seen[minutes] = 100 - used
    if set(seen) != set(floors):
        raise QuotaError('A required allowance window is unavailable.')
    return all(seen[window] > floor for window, floor in floors.items())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--interval', type=int, default=60, help='Seconds between checks, at least 60.')
    parser.add_argument('--five-hour-reserve', type=reserve, default=None)
    parser.add_argument('--weekly-reserve', type=reserve, default=None)
    args = parser.parse_args()
    if args.interval < 60:
        parser.error('Use an interval of at least 60 seconds.')
    binary = shutil.which('codex')
    if not binary:
        parser.error('Codex CLI was not found.')
    floors = {key: value for key, value in ((300, args.five_hour_reserve), (10080, args.weekly_reserve)) if value is not None}
    server = None
    try:
        first_account = None
        while True:
            try:
                if server is None:
                    server = Server(binary)
                    server.request('initialize', {'clientInfo': {'name': 'run_when_ready', 'version': '1'}})
                    server.send({'method': 'initialized', 'params': {}})
                account = server.request('account/read', {'refreshToken': False}).get('account')
                if not isinstance(account, dict) or account.get('type') != 'chatgpt':
                    raise QuotaError('A signed-in ChatGPT account is required.')
                result = server.request('account/rateLimits/read')
                account_id = result.get('accountId')
                if not isinstance(account_id, str) or not account_id:
                    raise QuotaError('Codex did not confirm the account identity.')
                if first_account is not None and account_id != first_account:
                    raise QuotaError('The signed-in account changed while waiting.')
                first_account = account_id
                if ready(result, floors):
                    print('Codex permits included usage.', flush=True)
                    return 0
                print('Waiting for included usage and requested reserves.', flush=True)
            except QuotaUnavailable as exc:
                if server is not None:
                    server.close()
                    server = None
                print(f'{exc} Retrying.', flush=True)
            time.sleep(args.interval)
    except (QuotaError, OSError, ValueError) as exc:
        print('Cannot check Codex readiness: ' + str(exc), file=sys.stderr)
        return 1
    finally:
        if server is not None:
            server.close()


if __name__ == '__main__':
    sys.exit(main())
