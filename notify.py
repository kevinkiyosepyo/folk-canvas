"""Deliver a text to iMessage via AppleScript / osascript."""
import os
import subprocess

# Text, phone number and sending account are passed as osascript run-handler
# arguments, so no manual string escaping is needed — AppleScript gets them
# verbatim. An empty fromAccount means "whichever iMessage account is first",
# which is the right default when only one is signed in.
_APPLESCRIPT = """
on run {targetPhone, targetMessage, fromAccount}
    tell application "Messages"
        set imServices to (every account whose service type = iMessage)
        if (count of imServices) is 0 then
            error "no iMessage account is signed in to Messages"
        end if
        if fromAccount is "" then
            set targetService to item 1 of imServices
        else
            set svcNames to description of every account whose service type = iMessage
            set svcIds to id of every account whose service type = iMessage
            set idx to 0
            repeat with i from 1 to (count of imServices)
                try
                    if ((item i of svcNames) as string) contains fromAccount or ((item i of svcIds) as string) contains fromAccount then
                        set idx to i
                        exit repeat
                    end if
                end try
            end repeat
            if idx is 0 then
                set available to ""
                repeat with n in svcNames
                    try
                        set available to available & (n as string) & ", "
                    end try
                end repeat
                error "no iMessage account matching '" & fromAccount & "'. available: " & available
            end if
            set targetService to item idx of imServices
        end if
        set targetBuddy to buddy targetPhone of targetService
        send targetMessage to targetBuddy
    end tell
end run
"""


_LIST_ACCOUNTS = """
tell application "Messages"
    set svcNames to description of every account whose service type = iMessage
    set out to ""
    repeat with n in svcNames
        try
            set out to out & (n as string) & linefeed
        end try
    end repeat
    return out
end tell
"""


class NotifyError(Exception):
    pass


def list_accounts():
    """Return the names of every iMessage account signed in to Messages."""
    proc = subprocess.run(
        ["osascript", "-e", _LIST_ACCOUNTS], capture_output=True, text=True
    )
    if proc.returncode != 0:
        raise NotifyError(f"couldn't read Messages accounts: {proc.stderr.strip()}")
    return [line.strip() for line in proc.stdout.splitlines() if line.strip()]


def send_imessage(text, phone=None, from_account=None):
    """Send `text` to `phone` (defaults to MY_PHONE) over iMessage.

    `from_account` (defaults to IMESSAGE_FROM) picks WHICH signed-in iMessage
    account sends. Leave it unset with a single account. Set it to the agent's
    own Apple ID when you want the agent to be a separate identity from you —
    otherwise, texting your own number renders every message twice (your blue
    sent copy plus the grey loopback delivery).
    """
    phone = phone or os.getenv("MY_PHONE")
    if not phone:
        raise NotifyError("MY_PHONE is not set. add your iMessage number to .env.")
    from_account = from_account if from_account is not None else os.getenv("IMESSAGE_FROM", "")

    proc = subprocess.run(
        ["osascript", "-e", _APPLESCRIPT, phone, text, from_account],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise NotifyError(
            f"osascript failed (code {proc.returncode}): {proc.stderr.strip()}\n"
            "make sure the Messages app is signed in and Terminal has Automation "
            "permission (System Settings > Privacy & Security > Automation)."
        )
    return True
