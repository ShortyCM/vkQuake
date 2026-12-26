# vkQuake-OpenXR

Quake with OpenXR stereoscopic rendering and head tracking, retaining mouse aiming and keyboard movement.

## Requirements

Windows x64, a Vulkan-capable graphics card, an OpenXR headset, and Quake game data.

## Install and launch

1. Extract all files into your Quake installation folder.
2. Start your headset's OpenXR software.
3. Run `vkQuake-OpenXR.exe`.

## Recenter

1. Sit in your playing position and look straight ahead.
2. Click **Mouse1** to recenter.
3. Click **Mouse1** to confirm, or **Mouse2** to retry.

To recenter later, enter `xr_recenter` in the Quake console.

## Steam Audio

Choose **Options > Sound > Renderer**. Standard stereo is the default. For headset headphones, select **Steam Audio HRTF Headphones** or enter `snd_renderer 1` in the console. Steam Audio also supports stereo, 4.0, 5.1 and 7.1 speakers. The surround modes with a subwoofer expose a 60?120 Hz crossover.

The listener follows the tracked head position and orientation, including recentering. Acoustic geometry uses the same world scale as `xr_units_per_meter`. The first visit to a map builds its acoustic scene and pathing data in the background. `snd_steam_info` shows simulation and cache status. `snd_steam_rebuild` regenerates the current map's data.

Keep `phonon.dll` beside the executable. If the runtime is unavailable, the game falls back to standard stereo.

### Building with Steam Audio

The Windows x64 project uses Steam Audio 4.8.1. To prepare the patched runtime and headers, use a separate [Valve Steam Audio checkout](https://github.com/ValveSoftware/steam-audio/tree/480dd64f513cc8a6437e7d5b9eb0d3f1d30c2fac) at revision `480dd64f513cc8a6437e7d5b9eb0d3f1d30c2fac`. Run `python Misc/build-steam-audio.py C:/path/to/steam-audio` before building the OpenXR solution. The helper stages the SDK in `build/steam-audio/sdk` and applies the convolution alignment and speaker panning fixes used by the desktop fork.

To use an existing SDK, set `STEAMAUDIO_SDK` or pass `/p:SteamAudioSDK=path` to MSBuild. The project reads headers from `include/` and copies the runtime from `lib/windows-x64/` along with the SDK notices. See [DISTRIBUTION.txt](DISTRIBUTION.txt) for the combined build's distribution terms.

## Mod downloads

The Mods menu can download and update supported KEX and Q1Tools add-ons over HTTPS. Keep the bundled libcurl DLL alongside the executable.
