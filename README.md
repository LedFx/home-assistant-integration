# LedFx for Home Assistant

> **This is a release candidate** until LedFx 3.0.0 is released: nearly finished, for people
> who want to try it now. It needs LedFx 3.0.0rc1 or newer. Back up Home Assistant before you
> install it. The next candidates and 1.0.0 will arrive as updates.
>
> Tell us how it goes in [LedFx#2881](https://github.com/LedFx/LedFx/issues/2881), even if
> everything works. Nobody has tried
> [giving the lights to another program](#give-the-lights-to-another-program) yet.

[LedFx](https://github.com/LedFx/LedFx) makes your LED lights move with your music. This
integration brings its lights, effects and scenes into Home Assistant, so that your
automations can use them: start a scene when the music starts, turn the lights off with
the rest of the house, or turn a strip red when somebody rings the doorbell.

It needs **LedFx 3.0.0** (or a release candidate of it) and **Home Assistant 2026.11**, or
newer. LedFx runs on a computer on your network or as
[a Home Assistant app](https://github.com/LedFx/home-assistant-app). What LedFx tells
Home Assistant stays on your network.

<!-- ha-marketplace:exclude-start -->
## Installation

1. Open LedFx in your Home Assistant's Marketplace:

   [![Open your Home Assistant instance and open a repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=LedFx&repository=home-assistant-integration&category=integration)

   If your Marketplace doesn't list LedFx yet, connect a GitHub account when it asks you to,
   then open the link again and add LedFx.
2. Press **Install**. The setup opens automatically.
3. If you closed the setup, start it again:

   [![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=ledfx)
<!-- ha-marketplace:exclude-end -->

## Setup

The setup opens once the integration is installed. To start it later, open **Settings >
Devices & services**, press **Add integration** and choose **LedFx**.

If LedFx runs as an app in the same Home Assistant, choose **Use the app** and confirm.
Otherwise, enter where it runs:

| Field | What to enter |
|---|---|
| Host | The IP address or name of the computer LedFx runs on. You can also paste the address of LedFx's page |
| Port | The port of LedFx's page, usually 8888 |
| Connect over HTTPS | Switch it on if LedFx has a certificate, or is behind a proxy that has one |
| Check the certificate | Leave it on. Only switch it off for a certificate that LedFx made itself |
| Certificate authority | The certificate of your own certificate authority (PEM text), if you have one |
| Access token | You're only asked for this if something in front of LedFx requires one. It's sent as `Authorization: Bearer …` |

Home Assistant can only reach LedFx on another computer if **Listen on** in LedFx's settings
is `0.0.0.0`. That's the default.

## What you get

Each LedFx light (each virtual, in its API) is a device with these entities:

| Entity | What it does |
|---|---|
| Light | On and off, brightness, and the effect. Choosing a color starts the Single Color effect |
| Preset | The preset of the running effect |
| Gradient | The colors of the running effect: one of LedFx's gradients, or one of your own. About two in three effects have one. For the others it's unavailable, and if the colors don't match any gradient, it's unknown |
| Problem | On when LedFx can't reach the light, such as a WLED without power. Its attributes say why and since when. LedFx only notices while it sends to the light, which can take half a minute, and only for types that answer, such as WLED. For the others it's unknown |

A light running the Blender effect is one light, with the three effects that it mixes. Choose
those on LedFx's page: until all three are set, the light stays dark. Save them there as a
preset, and Home Assistant can start that mix.

A light that a Blender shows as **Another light** appears here like any other. LedFx 3.0.0rc1
still left out the ones without LEDs.

LedFx itself is a device too:

| Entity | What it does |
|---|---|
| Scenes | One for each LedFx scene |
| Scene | The scene your lights are showing, whoever started it: Home Assistant, LedFx's page or a playlist. It's unknown while they show something else. If several are on at once, it's the one that started last |
| All lights | Turns every light off, and back on with what it was showing. While it's off, every light shows as off, and starting a light, a preset or a scene fails with a message. LedFx doesn't save this: after LedFx restarts, the lights are on |
| Brightness of all lights | At 50%, every light is half as bright as it's set to. It doesn't turn any light on, and LedFx saves it |
| Send to the lights | When it's off, LedFx stops sending pictures, so that another program can control the lights. See [below](#give-the-lights-to-another-program) |
| Playlist | Starts one of LedFx's playlists, and shows which one is playing. **No playlist** ends it, and the lights stay as they are |
| Next scene, Previous scene | Goes to another scene in the playlist. Unavailable when no playlist is playing |
| Pause playlist | While it's on, the playlist stays on its current scene. Unavailable when no playlist is playing |
| Sound input | What LedFx listens to |
| Sound | Whether LedFx hears something |
| Song | The title of the song that's playing, with its artist and album as attributes. LedFx has to get it from [a player or a server](https://docs.ledfx.app/en/latest/settings/now_playing.html), such as Music Assistant or Spotify |
| Part of the song | Whether LedFx hears a build-up, a drop, a breakdown or a normal part, about a second after it starts. It's unknown while LedFx hears nothing. LedFx has to work this out all the time, so the sensor is disabled until you enable it on LedFx's device page |
| Change the lights when the sound stops | The switch of the same name in LedFx's settings. What the lights then do, and after how long, you choose there |
| Update | Whether there's a newer LedFx, and what's new in it. LedFx only asks GitHub about this if you switched on **Check for updates** in its settings. Until then it's unknown, and Home Assistant never makes LedFx ask. The LedFx app has its own update entity instead of this one |

Lights, scenes and presets that you add, rename or delete in LedFx change here at once. A
renamed light keeps its entity ID, so your automations keep working.

Every light that LedFx can send to works, because Home Assistant only talks to LedFx: WLED,
E1.31, Art-Net, DDP, Philips Hue and
[the others](https://docs.ledfx.app/en/latest/devices/index_devices.html).

### The action `ledfx.set_effect`

Starts an effect with settings you choose, or changes the running one.

| Field | What it does |
|---|---|
| `effect` | The name of the effect, as in the light's list. Leave it out to keep the running effect |
| `preset` | The name of one of the effect's presets. A Blender preset includes the three effects that it mixes |
| `settings` | The effect's settings, named as in LedFx's API. They're applied on top of the preset. The three effects of a Blender aren't settings: use a preset for them |
| `restore_after` | How many seconds until the light goes back to what it was showing before |

If something is wrong with a setting, the action fails with LedFx's explanation.

### The action `ledfx.restore_effect`

Ends an effect early if `ledfx.set_effect` started it with `restore_after`. The light goes
back to what it was showing before, or turns off if it was off. If no such effect is
running, nothing happens.

### The action `ledfx.flash`

Shows a color for a moment on top of the running effect, which carries on underneath.

| Field | What it does |
|---|---|
| `color` | Red, green and blue as `[255, 0, 0]`, or a color that LedFx knows, such as `red` |
| `duration` | How many seconds the color stays on, up to 60. If you leave it out, half a second |
| `fade` | How many seconds the color then takes to fade out, up to 60. If you leave it out, half a second |

### The action `ledfx.show_message`

Scrolls a text across a matrix once. The light then goes back to what it was showing before, or
turns off if it was off. It only works on a light with more than one row.

| Field | What it does |
|---|---|
| `message` | The text. It can have Latin, Greek and Cyrillic letters, but no emoji |
| `color` | Red, green and blue as `[255, 0, 0]`, or a color that LedFx knows, such as `red`. If you leave it out, white |
| `speed` | How many letters go by each second, 3 if you leave it out. On a small matrix, LedFx can't go faster than about 3 |
| `size` | The height of the letters in percent of the matrix, from 10 to 150. If you leave it out, half the height, or all of it if the matrix has fewer than 16 rows |

- The message fades in and out with the light's **Transition** in LedFx. LedFx 3.0.0rc3 and older
  switch at once.
- A new message replaces one that's still scrolling.
- LedFx replaces `{title}`, `{artist}` and `{album}` in a text with the song that's playing.
- While **All lights** is off, it fails with a message.

Which one to use for a doorbell or an alarm:

| You want | Use |
|---|---|
| A short signal on the lights that are on | `ledfx.flash`. Lights that are off stay off, and it doesn't fail even if they all are |
| A signal on every light, including ones that are off | `ledfx.set_effect` with `restore_after`. A light that was off turns off again |
| An effect other than a plain color, or longer than a minute | `ledfx.set_effect` with `restore_after` |

### The same light twice

If the WLED itself is also in Home Assistant, you have two lights: WLED's light controls the
WLED, and LedFx's light controls what LedFx plays on it. The two devices list each other
under **Linked devices** on their pages, if LedFx is newer than 3.0.0rc1.

Home Assistant chooses the entity IDs. If two lights have the same name, the second one gets
`_2`, such as `light.boombox_2`. For a clearer ID, open the device of LedFx's light, rename it,
for example to "Boombox music", and choose **Recreate entity IDs** in its menu. Then use the
new ID in automations that had the old one.

### Give the lights to another program

While **Send to the lights** is off, the effects keep running, and you see them again once
you switch it back on. You can still start an effect or a scene in the meantime, but it won't
show.

What the lights show then depends on **Dark when a light stops** in LedFx's settings. It's on
unless you changed it, so all lights stay dark. To let another program control them, switch it
off once: a WLED then goes back to its own effect, and other lights keep their last picture.
LedFx doesn't save the pause: after LedFx restarts, it sends again.

Let Hyperion control the lights behind the TV while the TV is on:

```yaml
automation:
  - alias: Lights follow the TV
    triggers:
      - trigger: state
        entity_id: media_player.tv
        to: "on"
    actions:
      - action: switch.turn_off
        target:
          entity_id: switch.ledfx_send_to_the_lights
  - alias: Lights follow the music again
    triggers:
      - trigger: state
        entity_id: media_player.tv
        to: "off"
    actions:
      - action: switch.turn_on
        target:
          entity_id: switch.ledfx_send_to_the_lights
```

## Examples

Turn a strip red for ten seconds when somebody rings the doorbell. It then goes back to what it
was showing before, or turns off if it was off:

```yaml
automation:
  - alias: Doorbell on the shelf
    triggers:
      - trigger: state
        entity_id: binary_sensor.doorbell
        to: "on"
    actions:
      - action: ledfx.set_effect
        target:
          entity_id: light.shelf
        data:
          effect: Single Color
          settings:
            color: red
          restore_after: 10
```

Turn a strip red while the alarm is on. If nobody turns the alarm off, the strip goes back to
what it was showing after an hour:

```yaml
automation:
  - alias: Red alarm
    triggers:
      - trigger: state
        entity_id: alarm_control_panel.home
        to: "triggered"
    actions:
      - action: ledfx.set_effect
        target:
          entity_id: light.shelf
        data:
          effect: Single Color
          settings:
            color: red
          restore_after: 3600
  - alias: The alarm is over
    triggers:
      - trigger: state
        entity_id: alarm_control_panel.home
        from: "triggered"
    actions:
      - action: ledfx.restore_effect
        target:
          entity_id: light.shelf
```

Flash three times when the washing machine is done, without interrupting the effect:

```yaml
automation:
  - alias: The washing is done
    triggers:
      - trigger: state
        entity_id: sensor.washing_machine
        to: "done"
    actions:
      - repeat:
          count: 3
          sequence:
            - action: ledfx.flash
              target:
                entity_id:
                  - light.shelf
                  - light.desk
              data:
                color: [0, 80, 255]
            - delay: 1.5
```

Start a scene when LedFx hears music, and turn the lights off after five minutes of silence:

```yaml
automation:
  - alias: Party with the music
    triggers:
      - trigger: state
        entity_id: binary_sensor.ledfx_sound
        from: "off"
        to: "on"
    actions:
      - action: scene.turn_on
        target:
          entity_id: scene.ledfx_party
  - alias: Dark without music
    triggers:
      - trigger: state
        entity_id: binary_sensor.ledfx_sound
        to: "off"
        for: "00:05:00"
    actions:
      - action: light.turn_off
        target:
          entity_id:
            - light.shelf
            - light.desk
```

The second one turns off the lights themselves, not **All lights**, so that the doorbell
can still turn the strip red. While **All lights** is off, an automation stops at any step
that starts a LedFx light. Add `continue_on_error: true` to that step to run the rest.

When a scene starts, switch on something that LedFx doesn't control, and switch it off when
the scene ends. It doesn't matter who starts the scene:

```yaml
automation:
  - alias: Fog for the party
    triggers:
      - trigger: state
        entity_id: sensor.ledfx_scene
        to: "Party"
    actions:
      - action: switch.turn_on
        target:
          entity_id: switch.fog_machine
  - alias: No fog after the party
    triggers:
      - trigger: state
        entity_id: sensor.ledfx_scene
        from: "Party"
    actions:
      - action: switch.turn_off
        target:
          entity_id: switch.fog_machine
```

When a light turns red for a moment because somebody rings, the scene counts as over for that
long. If that matters, add `for: "00:00:15"` to the second trigger.

Show on a matrix that dinner is ready:

```yaml
script:
  dinner:
    alias: Dinner is ready
    sequence:
      - action: ledfx.show_message
        target:
          entity_id: light.matrix
        data:
          message: "Dinner is ready"
          color: [255, 120, 0]
```

Blow fog for two seconds at each drop. Enable **Part of the song** first:

```yaml
automation:
  - alias: Fog at the drop
    triggers:
      - trigger: state
        entity_id: sensor.ledfx_part_of_the_song
        to: "drop"
    actions:
      - action: switch.turn_on
        target:
          entity_id: switch.fog_machine
      - delay: 2
      - action: switch.turn_off
        target:
          entity_id: switch.fog_machine
```

Get a message when LedFx hasn't reached a light for five minutes:

```yaml
automation:
  - alias: The shelf doesn't answer
    triggers:
      - trigger: state
        entity_id: binary_sensor.shelf_problem
        to: "on"
        for: "00:05:00"
    actions:
      - action: notify.notify
        data:
          message: "{{ state_attr('binary_sensor.shelf_problem', 'reason') }}"
```

Start a playlist at sunset, and end it when everybody has left. In an automation, **No
playlist** is `none`:

```yaml
automation:
  - alias: Scenes for the evening
    triggers:
      - trigger: sun
        event: sunset
    actions:
      - action: select.select_option
        target:
          entity_id: select.ledfx_playlist
        data:
          option: "Evening"
  - alias: Dark when everybody has left
    triggers:
      - trigger: state
        entity_id: zone.home
        to: "0"
    actions:
      - action: select.select_option
        target:
          entity_id: select.ledfx_playlist
        data:
          option: "none"
      - action: light.turn_off
        target:
          entity_id: light.shelf
```

End the playlist before you turn the lights off, as shown here. Otherwise its next scene
turns them back on.

Change the lights' colors at sunset, whichever effects are running:

```yaml
automation:
  - alias: Colors of the sunset
    triggers:
      - trigger: sun
        event: sunset
    actions:
      - action: select.select_option
        target:
          entity_id:
            - select.shelf_gradient
            - select.desk_gradient
        data:
          option: "Sunset"
```

Start a scene when a certain artist plays:

```yaml
automation:
  - alias: Daft Punk
    triggers:
      - trigger: state
        entity_id: sensor.ledfx_song
        attribute: artist
        to: "Daft Punk"
    actions:
      - action: scene.turn_on
        target:
          entity_id: scene.ledfx_party
```

Dim everything at ten in the evening, including anything that starts later, and go back to
full brightness in the morning:

```yaml
automation:
  - alias: Dim LedFx at night
    triggers:
      - trigger: time
        at: "22:00:00"
    actions:
      - action: number.set_value
        target:
          entity_id: number.ledfx_brightness_of_all_lights
        data:
          value: 30
  - alias: LedFx as bright as before
    triggers:
      - trigger: time
        at: "08:00:00"
    actions:
      - action: number.set_value
        target:
          entity_id: number.ledfx_brightness_of_all_lights
        data:
          value: 100
```

Get a message when a newer LedFx is out:

```yaml
automation:
  - alias: A newer LedFx
    triggers:
      - trigger: state
        entity_id: update.ledfx_update
        to: "on"
    actions:
      - action: notify.notify
        data:
          message: "LedFx {{ state_attr('update.ledfx_update', 'latest_version') }} is out"
```

Home Assistant can't install it. LedFx's own page can, or tells you how to get it.

## Coming from MQTT

LedFx can also show its lights through MQTT. If you use both, each light appears twice.

- **If you set up the LedFx app,** the setup tells you that the lights from MQTT will go away,
  and deletes LedFx's MQTT connection to Home Assistant once you confirm.
- **If you use LedFx without the app,** a repair asks which one you want to keep.
- **Instead of the Scene Selector,** each LedFx scene is now a scene in Home Assistant, and the
  **Scene** sensor shows which one is on.

The integration's lights are new entities, so choose them in the automations that used the old
ones. A connection to an MQTT broker that isn't for Home Assistant always stays.

## Coming from another integration for LedFx

Home Assistant can only have one integration called `ledfx`. To change over, for example from
[hass-ledfx](https://github.com/shuricksumy/hass-ledfx):

1. Uninstall the old integration in the Marketplace. That also deletes its entry under
   **Settings > Devices & services**. If you copied it to `custom_components/ledfx` yourself,
   delete the entry and that folder.
2. Restart Home Assistant.
3. Install this one, and enter LedFx's address again in its setup.

If an old entry is still there, this integration takes over its address. Your lights,
presets and scenes are stored in LedFx, so they stay.

What's different in your dashboards and automations:

- **All entities are new.** If another integration, such as WLED, has a light with the same
  name, LedFx's light gets `_2` at the end: [how to change that](#the-same-light-twice).
- **Presets are no longer in the list of effects.** Instead of `rain - ripples` there, choose
  the preset in the light's **Preset** list, or start both with
  [`ledfx.set_effect`](#the-action-ledfxset_effect).
- **You can't use a username and password** for something in front of LedFx, only a token.

## How it stays up to date

LedFx tells Home Assistant about each change over a connection that stays open. If that
connection drops, the entities are unavailable until Home Assistant reaches LedFx again. It
tries at least once a minute. It also reads everything again every 15 minutes. In LedFx's list
of connected clients, it's called "Home Assistant", followed by a few characters.

## What it doesn't do

- It doesn't find a LedFx on another computer automatically. You enter its address.
- It doesn't add lights to LedFx, and the only LedFx settings it changes are the sound input,
  the brightness of all lights, and whether the lights change when the sound stops. Use
  LedFx's own page for the rest.
- It can't log in with a username and password to something in front of LedFx, only with a
  token.
- The gradient is the only effect setting with its own entity. For the others, use the
  action, or make a preset in LedFx.
- While an effect other than Single Color is running, Home Assistant doesn't show a color for
  the light.

## If something doesn't work

**Could not connect.** Open LedFx's page from another computer with the same address. If
that doesn't work either, set **Listen on** in LedFx's settings to `0.0.0.0`, and check the
firewall on the computer LedFx runs on.

**LedFx refused the name.** LedFx only answers to names that it knows. Use its IP address, or
add the name to `allowed_hosts`: see
[Names that LedFx answers to](https://docs.ledfx.app/en/latest/security.html#names-that-ledfx-answers-to).

**Two LedFx have the same ID.** This happens when the settings of one were copied to the
other. Stop one of them, remove the line `instance_id` from its `config.json`, and start it
again.

**LedFx has been reinstalled or reset.** Home Assistant no longer recognizes it. Open
**Settings**, then **Repairs**, and reconnect. Lights and scenes that are still in LedFx keep
their names, rooms and automations. To get your old LedFx settings back, import them in LedFx
first. If LedFx moved to a new address, choose **Reconfigure** in the entry's menu instead.

**This version of the integration can't read LedFx.** Update both. Test builds of LedFx may
be missing something that the integration needs.

**The app isn't offered.** Restart the LedFx app, then press **Add integration** again. If
the app's port changes, Home Assistant follows automatically.

To report a problem, open the entry's menu and choose **Download diagnostics**. The file
contains no addresses or tokens. Then
[open an issue](https://github.com/LedFx/home-assistant-integration/issues).

## Removing it

1. Under **Settings > Devices & services > LedFx**, open the entry's menu and choose
   **Delete**.
2. Uninstall LedFx in the Marketplace, and restart Home Assistant.

If you only uninstall the LedFx app, the entry stays until you delete it. LedFx itself keeps
its lights and scenes.

<!-- ha-marketplace:exclude-start -->
## Working on it

```shell
mise run check  # format, lint, types and workflows
mise run test
```

These tests run against a small stand-in for LedFx, in `tests/fake_ledfx.py`, and take
seconds. LedFx's own API description is used to check both what the stand-in is asked and what
it answers. When that description changes in LedFx, make a new copy of it:

```shell
uv run python scripts/cut_ledfx_api.py ../LedFx/openapi
```

Two scripts run the integration with the real programs, on Linux and with Docker. Nothing in
them reaches your lights or your network:

| Command | What it runs | How long |
|---|---|---|
| `scripts/try-ledfx` | The integration with LedFx's `main` | 1 minute |
| `scripts/try-ledfx ~/dev/LedFx` | The same with your own checkout of LedFx, after `uv sync` there. No Docker | 1 minute |
| `scripts/try-home-assistant` | A whole Home Assistant beside LedFx, with an MQTT broker | 2 minutes, and a download of 3.7 GB the first time |

Anything after those arguments is passed on to pytest, such as `-k preset` in
`scripts/try-ledfx ~/dev/LedFx -k preset`. Tests of what a light does belong in
`tests/with_ledfx`. `tests/with_home_assistant` is only for what needs a whole Home Assistant:
its forms and texts, restarts, and MQTT.

The commands with `mise` need [mise](https://mise.jdx.dev). `check` is what CI runs: the
[checks that LedFx's repositories share](https://github.com/LedFx/.github#checks), and mypy.

Each night, `nightly.yml` tests LedFx's `main` with the latest Home Assistant and with its
beta, unless nothing has changed since the last green night. It also fails if
Home Assistant's log says that the integration uses something deprecated.

Pull requests go into `main` through GitHub's
[merge queue](https://github.com/LedFx/.github/blob/main/docs/merge-queue.md), which checks
each one again together with those ahead of it.

To release a version, such as 1.2.0:

1. Set `"version": "1.2.0"` in `custom_components/ledfx/manifest.json`, on `main`.
   An admin pushes this straight to `main`, past the merge queue.
2. Wait until that commit's checks are green.
3. Make the release. Its tag is the version in the manifest, without a `v`, and its notes are
   what people read before they update:

   ```shell
   gh release create 1.2.0 --title 1.2.0 --notes-file notes.md
   ```

The Marketplace offers it as an update a few hours later.

Release candidates, such as 1.2.0rc1, are made the same way. Only add `--prerelease` if there's
already a finished release: without one, the Marketplace installs `main` instead of a
prerelease.
<!-- ha-marketplace:exclude-end -->

## License

[GNU General Public License, version 3](LICENSE), like LedFx itself.
