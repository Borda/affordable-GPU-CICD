#!/bin/sh
# Runs the project's `install` commands and then its `run` commands, with one time limit for both.
# Plain shell, because the image may have no Python. Usage: sh start.sh SECONDS
#
# Expects, next to the folder of this script: `project/` and `output/`.
# Leaves the file `state` there: "install CODE", "run CODE" or "timeout PHASE".

root=$(cd "$(dirname "$0")/.." && pwd) || exit 90
end=$(($(date +%s) + $1))
grace=10 # seconds to react to the time limit before everything is killed
rm -f "$root/state" "$root/expired"
mkdir -p "$root/output"
cd "$root/project" || exit 90

# Without `pipefail`, `pytest | tee log` would pass with failing tests. A shell that lacks it ends with an error.
shell="sh -eo pipefail"
command -v bash >/dev/null 2>&1 && shell="bash -eo pipefail"

send() { # SIGNAL PID
    kill "-$1" "-$2" 2>/dev/null # the minus before the number means the whole group
}

phase() { # NAME
    [ -s "$root/job/$1.sh" ] || return 0
    echo "== $1"
    # `setsid` puts a phase and everything it starts into one group that can be stopped together. An image
    # without it fails here, because a program left in the background would hold the job until the time limit.
    setsid $shell "$root/job/$1.sh" </dev/null &
    pid=$!
    left=$((end - $(date +%s)))
    [ "$left" -gt 0 ] || left=0
    # Without the redirection, the forgotten `sleep` would keep the output open after the end.
    (
        sleep "$left"
        : >"$root/expired"
        send TERM "$pid"
        sleep "$grace"
        send KILL "$pid"
    ) >/dev/null 2>&1 &
    watchdog=$!
    wait "$pid"
    code=$?
    if [ -f "$root/expired" ]; then
        # The shell ends at once, but for example pytest may still be saving its results.
        waited=0
        while [ "$waited" -lt "$grace" ] && send 0 "$pid"; do
            sleep 1
            waited=$((waited + 1))
        done
    fi
    { kill "$watchdog" && wait "$watchdog"; } 2>/dev/null # `wait` keeps bash from reporting it
    send KILL "$pid" # what the commands left running in the background
    if [ -f "$root/expired" ]; then
        echo "timeout $1" >"$root/state"
        return 124
    fi
    echo "$1 $code" >"$root/state"
    return "$code"
}

phase install && phase run
