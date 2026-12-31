# LedFx for Home Assistant

> **This is a release candidate** until LedFx 3.0.0 is out: nearly finished, for people who
> want to try it now. It needs LedFx 3.0.0rc1 or newer. Make a backup of Home Assistant
> first. The next candidates and 1.0.0 then come as updates.
>
> Tell us how it goes in [LedFx#2881](https://github.com/LedFx/LedFx/issues/2881), also when
> everything works. Nobody has tried yet to
> [give the lights to another program](#give-the-lights-to-another-program).

[LedFx](https://github.com/LedFx/LedFx) lets LED lights move with your music. This
integration brings its lights, effects and scenes to Home Assistant, so that your
automations can use them: start a scene when the music starts, turn the lights off with
the rest of the house, or make a strip red when somebody rings.

It needs **LedFx 3.0.0** (or its candidate) and **Home Assistant 2026.11**, or newer. LedFx
runs on a computer in your network or as
[an app of Home Assistant](https://github.com/LedFx/home-assistant-app). What LedFx tells
Home Assistant stays in your network.

<!-- ha-marketplace:exclude-start -->
## Installation

1. Open LedFx in the Marketplace of your Home Assistant:

   [![Open your Home Assistant instance and open a repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=LedFx&repository=home-assistant-integration&category=integration)

   If your Marketplace doesn't know LedFx yet, it offers to add it. For that it asks you to
   connect a GitHub account.
2. Select **Install**. The setup opens by itself.
3. If you closed the setup, start it again:

   [![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=ledfx)
<!-- ha-marketplace:exclude-end -->

## Setup

The setup opens after the installation. To start it later, go to **Settings > Devices &
services**, select **Add integration** and choose **LedFx**.

If LedFx runs as an app of the same Home Assistant, the setup offers it, and you only
confirm. Otherwise you enter where it runs:

| Field | What to enter |
|---|---|
| Host | The IP address or the name of the computer that LedFx runs on. You can also paste the address of LedFx's page |
| Port | The port of LedFx's page, usually 8888 |
| Connect over HTTPS | Turn it on for a LedFx with a certificate, or behind a proxy that has one |
| Check the certificate | Leave it on. Turn it off only for a certificate that LedFx made itself |
| Certificate authority | The certificate of your own authority (PEM text), if you have one |
| Access token | Asked for only if something in front of LedFx wants one. It is sent as `Authorization: Bearer …` |

Home Assistant can reach LedFx on another computer only if LedFx's setting **Listen on** is
`0.0.0.0`.

## What you get

Each light of LedFx (each of its virtuals) is a device with three entities:

| Entity | What it does |
|---|---|
| Light | On and off, brightness, and the effect. A color starts the effect Single Color |
| Preset | The preset of the effect that runs |
| Gradient | The colors of the effect that runs: one of LedFx's gradients, or of your own. Two effects in three have one. For the others it is unavailable, and for colors that no gradient has it is unknown |

A light with the effect Blender is one light, with the three effects that it mixes. Choose
them on LedFx's page: until it has all three, the light stays dark. Save them there as a
preset, and Home Assistant can start that mix.

A light that a Blender shows as **Another light** is here like any other. LedFx 3.0.0rc1 still
left out those without LEDs.

LedFx itself is a device too:

| Entity | What it does |
|---|---|
| Scenes | One for each scene of LedFx |
| Scene | The scene that the lights show, whoever started it: Home Assistant, LedFx's page or a playlist. It is unknown while they show something else. Of several at once, it is the one that came last |
| All lights | Turns every light off, and on again with what it showed. While it is off, every light shows as off, and starting a light, a preset or a scene fails and says so. LedFx doesn't save this: after a restart of LedFx the lights are on |
| Brightness of all lights | At 50 %, each is half as bright as it is set to. It switches no light on, and LedFx saves it |
| Send to the lights | Off, LedFx sends no more pictures, so that another program can have the lights. See [below](#give-the-lights-to-another-program) |
| Playlist | Starts one of LedFx's playlists, and shows which one plays. **No playlist** ends it, and the lights stay as they are |
| Next scene, Previous scene | Another scene of the playlist. Unavailable while none plays |
| Pause playlist | On, the playlist stays at its scene. Unavailable while none plays |
| Sound input | What LedFx listens to |
| Sound | Whether LedFx hears something |
| Song | The title of the song that plays, with artist and album as attributes. LedFx has to know it from [a player or a server](https://docs.ledfx.app/en/latest/settings/now_playing.html), such as Music Assistant or Spotify |
| Update | Whether there is a newer LedFx, with what is new in it. LedFx asks GitHub for that only if you turned on **Check for updates** in its settings. Until then this is unknown, and Home Assistant never makes it ask. If LedFx is an app of this Home Assistant, the app has an update entity of its own, and this one isn't there |

A light, scene or preset that you add, rename or delete in LedFx changes here too, at
once. A renamed light keeps its entity ID, so automations go on working.

Every light that LedFx can send to works, as Home Assistant only talks to LedFx: WLED,
E1.31, Art-Net, DDP, Philips Hue and
[the others](https://docs.ledfx.app/en/latest/devices/index_devices.html).

### The action `ledfx.set_effect`

It starts an effect with settings of your choice, or changes the one that runs.

| Field | What it does |
|---|---|
| `effect` | The name of the effect, as in the light's list. Without it, the effect that runs goes on |
| `preset` | The name of a preset of that effect. One of a Blender brings the three effects that it mixes |
| `settings` | Settings of the effect, as LedFx's API names them. They come on top of the preset. The three effects of a Blender aren't settings: use a preset for them |
| `restore_after` | After how many seconds the light goes back to what it showed before |

LedFx says what is wrong with a setting, and the action fails with that message.

### The action `ledfx.restore_effect`

It ends an effect that `ledfx.set_effect` started with `restore_after`, before its time
is up. The light shows again what it did before, or goes off if it was off. If no such
effect runs, nothing happens.

### The action `ledfx.flash`

It shows a color for a moment, over the effect that runs. The effect goes on below it.

| Field | What it does |
|---|---|
| `color` | Red, green and blue as `[255, 0, 0]`, or a color that LedFx knows, such as `red` |
| `duration` | How many seconds the color stays, up to 60. Without it, half a second |
| `fade` | How many seconds it then takes to fade away, up to 60. Without it, half a second |

Which one to take for a doorbell or an alarm:

| You want | Take |
|---|---|
| A short sign on the lights that are on | `ledfx.flash`. Lights that are off stay off, and nothing fails if all of them are |
| A sign on every light, also those that are off | `ledfx.set_effect` with `restore_after`. A light that was off goes off again |
| Another effect than a plain color, or longer than a minute | `ledfx.set_effect` with `restore_after` |

### The same light twice

If Home Assistant also has the WLED itself, there are two lights: that of WLED controls the
WLED, and that of LedFx what LedFx plays there. The pages of the two devices show each other
under **Linked devices**, if LedFx is newer than 3.0.0rc1.

Home Assistant makes the entity IDs, and the second of two with the same name gets `_2`, such
as `light.boombox_2`. For a clearer one, open the device of LedFx's light, rename it, such as
to "Boombox music", and choose **Recreate entity IDs** in its menu. Automations that use the
old ID need the new one then.

### Give the lights to another program

While **Send to the lights** is off, what runs on the lights goes on, and it shows again
once the switch is on. Starting an effect or a scene works meanwhile, but nobody sees it.

What the lights show then depends on **Dark when a light stops** in LedFx's settings. It
is on unless you changed it, and all lights stay dark. Turn it off once to let another
program have them: a WLED then goes back to its own effect, and others keep the last
picture. LedFx doesn't save the pause: after a restart of LedFx it sends again.

Leave the lights behind the TV to Hyperion while the TV is on:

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

Make a strip red for ten seconds when somebody rings. Then it shows again what it did
before, or goes off if it was off:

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

Make a strip red while the alarm is on. If nobody turns the alarm off, the strip goes back
to what it did after an hour:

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

Flash three times when the washing machine is done, without a break in the effect:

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

Start a scene when LedFx hears music, and turn the lights off after five quiet minutes:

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
can still make the strip red. While **All lights** is off, an automation stops at the step
that starts a light of LedFx. With `continue_on_error: true` on that step, the rest runs.

Let something that LedFx doesn't control go with a scene, whoever starts that:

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

A light that turns red for a moment, when somebody rings, ends the scene for as long.
Put `for: "00:00:15"` into the second trigger if that matters.

Play a playlist from sunset on, and end it when everybody has left. In an automation, **No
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

End the playlist before you turn the lights off, as here. Its next scene would light them
again.

Give the lights other colors at sunset, whichever effects run:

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

Start a scene for an artist:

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

Dim everything at ten in the evening, also what starts later, and end that in the morning:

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

Tell somebody that a newer LedFx is out:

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

Home Assistant can't install it. LedFx's own page can, or says how you get it.

## Coming from MQTT

LedFx can also show its lights through MQTT. With both, each light is there twice.

- If you set up the LedFx app here, the setup says so and deletes LedFx's MQTT connection
  to Home Assistant once you confirm.
- For another LedFx, a repair asks which one you want to keep.
- In place of the **Scene Selector**, the scenes start one, and the sensor **Scene** says
  which one shows.

The new lights are new entities: choose them in the automations that used the old ones.
A connection to an MQTT broker that isn't for Home Assistant always stays.

## Coming from another integration for LedFx

Home Assistant keeps one integration with the name `ledfx`. This is how you change over, for
example from [hass-ledfx](https://github.com/shuricksumy/hass-ledfx):

1. Uninstall the old integration in the Marketplace. That deletes its entry under
   **Settings > Devices & services** too. If you copied it to `custom_components/ledfx`,
   delete the entry and that folder yourself.
2. Restart Home Assistant.
3. Install this one, and enter the address of LedFx again in its setup.

If an old entry is still there, this integration takes over its address. Your lights,
presets and scenes are in LedFx and stay.

What is different in your dashboards and automations:

- **All entities are new.** If another integration has a light of the same name, such as
  WLED, the one of LedFx gets `_2` at its end:
  [how to change that](#the-same-light-twice).
- **Presets aren't in the list of effects any more.** In place of `rain - ripples` there, choose
  the preset in the light's select, or start both with
  [`ledfx.set_effect`](#the-action-ledfxset_effect).
- **A login** with a user name and a password in front of LedFx doesn't work here, only a
  token.

## How it stays up to date

LedFx tells Home Assistant of each change over a connection that stays open. If that
ends, the entities are unavailable until Home Assistant reaches LedFx again, which it
tries at least once a minute. Every 15 minutes it also reads everything once. LedFx's list
of connected clients has it as "Home Assistant" with a few characters after it.

## What it doesn't do

- It doesn't find a LedFx on another computer by itself. You enter its address.
- It doesn't add lights to LedFx, and of LedFx's settings it changes only the sound input
  and the brightness of all lights. LedFx's own page does the rest.
- A login with a user name and a password in front of LedFx doesn't work, only a token.
- Of the settings of an effect, only the gradient is an entity. For the others, use the
  action, or make a preset in LedFx.
- While another effect than Single Color runs, the light shows no color.

## If something doesn't work

**Could not connect.** Open LedFx's page from another computer with the same address. If
that fails, set **Listen on** in LedFx's settings to `0.0.0.0`, and check the firewall of
its computer.

**LedFx refused the name.** LedFx answers only to names that it knows. Use its IP address,
or add the name in LedFx's settings.

**Two LedFx have the same id.** That happens when the settings of one were copied to the
other. Stop one of them, take the line `instance_id` out of its `config.json`, and start it
again.

**LedFx has been reinstalled or reset.** Home Assistant no longer recognizes it. Open
**Settings**, then **Repairs**, and reconnect. Lights and scenes that are still in LedFx keep
their names, rooms and automations. To get your old LedFx settings back, import them in LedFx
first. If LedFx moved to a new address, choose **Reconfigure** in the menu of the entry.

**This version of the integration can't read LedFx.** Update both. Test builds of LedFx can
lack something that the integration needs.

**The app isn't offered.** Restart the LedFx app, then choose **Add integration** again. If
the app gets another port, Home Assistant follows it by itself.

For a report, open the menu of the entry and select **Download diagnostics**. The file has
no addresses and no token in it. Then
[open an issue](https://github.com/LedFx/home-assistant-integration/issues).

## Removing it

1. Under **Settings > Devices & services > LedFx**, open the menu of the entry and select
   **Delete**.
2. Uninstall LedFx in the Marketplace, and restart Home Assistant.

If you uninstall only the LedFx app, the entry stays until you delete it. LedFx itself keeps
its lights and scenes.

<!-- ha-marketplace:exclude-start -->
## Working on it

```shell
mise run check  # format, lint, types and workflows
mise run test
```

These tests run against a small stand-in for LedFx, in `tests/fake_ledfx.py`, and take
seconds. LedFx's own description of its API checks what the stand-in is asked and what it
answers. When that changes in LedFx, cut a new copy of it:

```shell
uv run python scripts/cut_ledfx_api.py ../LedFx/openapi
```

Two scripts run it with the real ones, on Linux and with Docker. Nothing in them reaches
your lights or your network:

| Command | What it runs | How long |
|---|---|---|
| `scripts/try-ledfx` | The integration with LedFx's `main` | 1 minute |
| `scripts/try-ledfx ~/dev/LedFx` | The same with your own checkout of LedFx, after `uv sync` there. No Docker | 1 minute |
| `scripts/try-home-assistant` | A whole Home Assistant beside LedFx, with an MQTT broker | 2 minutes, and a download of 3.7 GB once |

What comes after goes to pytest, such as `scripts/try-ledfx ~/dev/LedFx -k preset`. A test of
what a light does belongs in `tests/with_ledfx`. In `tests/with_home_assistant` is only what
needs a whole Home Assistant: its forms and texts, restarts, and MQTT.

The commands with `mise` need [mise](https://mise.jdx.dev). `check` is what CI runs: the
[checks that LedFx's repositories share](https://github.com/LedFx/.github#checks), and mypy.

Each night `nightly.yml` tests with the newest LedFx and Home Assistant, and with Home
Assistant's beta, unless nothing has changed since the last green night. It is red too when
Home Assistant's log says that the integration uses something old.

A pull request goes into `main` through GitHub's
[merge queue](https://github.com/LedFx/.github/blob/main/docs/merge-queue.md), which checks
it once more on top of what is ahead of it.

To release a version, such as 1.2.0:

1. Set `"version": "1.2.0"` in `custom_components/ledfx/manifest.json`, on `main`.
   An admin pushes this straight to `main`, past the merge queue.
2. Wait until the checks of that commit are green.
3. Make the release. Its tag is the version of the manifest, without a `v`, and its notes are
   what people read before they update:

   ```shell
   gh release create 1.2.0 --title 1.2.0 --notes-file notes.md
   ```

The Marketplace offers it as an update a few hours later.

A candidate, such as 1.2.0rc1, is made the same way. Add `--prerelease` only if there is a
finished release already: without one, the Marketplace installs `main` in place of a
prerelease.
<!-- ha-marketplace:exclude-end -->

## License

[GNU General Public License, version 3](LICENSE), as LedFx itself.
