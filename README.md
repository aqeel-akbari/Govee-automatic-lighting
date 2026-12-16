# Govee Sunlight

`govee_sunlight.py` makes a Govee light follow the day like the sun. It uses the
Govee Developer API to change the light's brightness and colour every minute.

## Requirements

- Python 3.9 or newer
- A Govee API key. Request one in the Govee Home app under
  **Profile → Settings → Apply for API Key**. Govee sends the key by email.
- A Govee light that supports brightness and RGB colour control through the API.

## Setup

1. Open a terminal in this folder:

   ```bash
   cd "/.../Automated-lighting"
   ```

2. Put your API key in a file called `.env` in this folder:

   ```bash
   echo 'GOVEE_API_KEY=your-key-here' > .env
   ```

   `.env` is listed in `.gitignore`, so it won't be committed. You can also set the
   key for the current shell with `export GOVEE_API_KEY="your-key-here"`. A key set
   in the shell overrides the one in `.env`.

3. Find your light's device ID and model (SKU):

   ```bash
   python3 govee_sunlight.py --list
   ```

   Example output:

   ```
   Bedroom Lamp              sku=H6199  device=AA:BB:CC:DD:EE:FF:11:22
   ```

   Use the `sku` and `device` values in the commands below.

## Usage

### Run the schedule

```bash
python3 govee_sunlight.py --device AA:BB:CC:DD:EE:FF:11:22 --sku H6199
```

The script turns the light on, sets it to the right brightness and colour for the
current time, then updates it every minute. It prints a line each time it changes
the light. Press **Ctrl+C** to stop it.

### Preview the day without touching the light

```bash
python3 govee_sunlight.py --dry-run
```

This prints the target brightness and colour for every 30 minutes of the day. It
doesn't need an API key.

### Check what the light is doing now

```bash
python3 govee_sunlight.py --device AA:BB:CC:DD:EE:FF:11:22 --sku H6199 --status
```

This shows whether the light is online, its power, brightness and colour, and what
the schedule wants at this moment.

### Set the light once and exit

```bash
python3 govee_sunlight.py --device AA:BB:CC:DD:EE:FF:11:22 --sku H6199 --once
```

To test how a particular time looks, add `--at`:

```bash
python3 govee_sunlight.py --device AA:BB:CC:DD:EE:FF:11:22 --sku H6199 --once --at 17:00
```

## Options

| Option            | What it does                                                                 |
|-------------------|------------------------------------------------------------------------------|
| `--list`          | Lists the devices on your Govee account, then exits.                         |
| `--device ID`     | Device ID from `--list`. Needed for everything except `--list` and `--dry-run`. |
| `--sku MODEL`     | Device model from `--list`, for example `H6199`.                             |
| `--dry-run`       | Prints the day's brightness and colour curve, then exits.                    |
| `--status`        | Shows the light's current state next to the scheduled state, then exits.     |
| `--once`          | Sets the light once, then exits.                                             |
| `--at HH:MM`      | With `--once`, sets the light as if it were this time.                       |
| `--sunrise MIN`   | Length of the sunrise ramp before 09:00 in minutes. Default `30`. Use `0` to jump straight to the morning setting. |
| `--resync MIN`    | Resends power, brightness and colour every MIN minutes, in case someone changed the light in the app or it lost power. Default `15`. Use `0` to turn it off. |
| `--api-key KEY`   | Passes the API key directly. Avoid this if you can: the key ends up in your shell history. |
| `-h`, `--help`    | Shows the built-in help.                                                     |

## Keeping it running

The script runs only while the terminal it was started from stays open. To keep it
running after you close the terminal, use one of these.

**tmux** (start it, then detach with `Ctrl+B`, then `D`):

```bash
tmux new -s sunlight 'python3 govee_sunlight.py --device AA:BB:CC:DD:EE:FF:11:22 --sku H6199'
```

Reattach later with `tmux attach -t sunlight`.

**nohup** (output goes to `sunlight.log`):

```bash
nohup python3 govee_sunlight.py --device AA:BB:CC:DD:EE:FF:11:22 --sku H6199 > sunlight.log 2>&1 &
```

Stop it with `pkill -f govee_sunlight.py`.

**systemd user service** (starts automatically when you log in). Create
`~/.config/systemd/user/govee-sunlight.service`:

```ini
[Unit]
Description=Govee sunlight schedule
After=network-online.target

[Service]
WorkingDirectory=/home/grimm/Projects/govee lights/Automated-lighting
ExecStart=/usr/bin/python3 govee_sunlight.py --device AA:BB:CC:DD:EE:FF:11:22 --sku H6199
Restart=on-failure
RestartSec=30

[Install]
WantedBy=default.target
```

Then enable and start it:

```bash
systemctl --user daemon-reload
systemctl --user enable --now govee-sunlight
journalctl --user -u govee-sunlight -f   # follow the log
```

The script reads `.env` from `WorkingDirectory`, so the key doesn't need to go in
the service file.

## Changing the schedule

Edit the `SCHEDULE` list near the top of `govee_sunlight.py`. Each entry is:

```python
(hour, minute, brightness_percent, 0xRRGGBB_colour, fade_to_next_entry)
```

If `fade_to_next_entry` is `True`, brightness and colour blend smoothly to the next
entry. If it's `False`, the setting stays fixed until the next entry. Keep the
entries in time order. Run `--dry-run` afterwards to check the result.

## Troubleshooting

- **"No API key found"**: `.env` is missing or doesn't contain `GOVEE_API_KEY=...`.
  The script looks for `.env` in the current folder and next to the script.
- **"Govee API returned 401"**: the API key is wrong or has been revoked.
- **"Pass --device and --sku"**: run `--list` and copy both values into the command.
- **"This device does not report brightness/colour control"**: the device can't be
  controlled this way through the Govee API.
- **"update failed … (will retry)"**: a network error or Govee rate limit. The script
  waits 10 seconds and tries again, so you can usually ignore it.
