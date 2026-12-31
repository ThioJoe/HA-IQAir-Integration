# Home Assistant IQAir Cloud Integration

A Home Assistant integration for controlling IQAir air purifiers via the IQAir Cloud API.

NOTES: 
- This requires a device that can connect to WiFi and supports the IQAir Cloud API. I have not figured out a way to control it purely locally.
- I made this using my "GC Multigas XE" device as reference, it might not support all features of other devices. Post an issue thread if you run into issues.
- This uses undocumented Cloud APIs so might not work perfectly forever if something changes on the back end.
- I don't know how long the login token lasts. If it stops working, Home Assistant will ask you to sign in again.

## Features

- **Live Updates**: Changes made on the device or in the IQAir app show up right away.
- **Fan Control**: Turn the device on/off and set the fan speed.
- **Switch Entities**:
    - Toggle Smart Mode (Auto Mode).
    - Enable/disable the Control Panel Lock.
    - Turn the Display Light on or off.
- **Select Entities**:
    - Choose the Smart Mode Profile (e.g., Quiet, Balanced, Max).
    - Adjust the Display Brightness level.
- **Identify (Blink) Button**: Makes the light on the device blink for about 10 seconds. It's on the device's page under "Diagnostic".
- **Sensors**:
    - Remaining life of each filter, with the estimated days left as an attribute.
    - PM2.5 and US Air Quality Index, for devices with a particle sensor.

## Installation

### HACS Custom Repository Install (Recommended - To know about updates)

1. Within the HACS page, click the menu at the top right > then click "Custom Repositories".
2. Within the "Repository Field" enter `ThioJoe/HA-IQAir-Integration` . For the "Type" field select "Integration"
3. Search / filter for the one called "IQAir Cloud Integration" and click it. Then install by clicking the "Download" button.
4. Reboot Home Assistant. For setup, see the section below titled "Configuration".

### Manual Installation

1.  Copy the `iqair_cloud` folder from this repository into your Home Assistant `custom_components` directory.
2.  Restart Home Assistant.

## Configuration

1.  Navigate to **Settings** > **Devices & Services** in Home Assistant.
2.  Click the **Add Integration** button.
3.  Search for "IQAir Cloud" and select it.
4.  Enter the email and password for your IQAir account. They are only used to sign in and are not saved.
5.  The integration will discover your devices. Select the device you wish to add.
6.  To add another device from the same account, add the integration again. It uses the saved login, so you don't need to enter your password again.

If you are updating from version 1.1.2 or older, Home Assistant will ask you to sign in again, because the integration now uses the same API as the IQAir mobile app.

## Example Screenshot

<p align="center"><img width="766" height="419" alt="image" src="https://github.com/user-attachments/assets/986c909f-6d27-4b31-ae4f-b6d126040316" /></p>

# Extras

## Tools

- `gRPC Decode.html`: The cloud API sends and receives GRPC requests encoded as base64, so this browser based tool lets you paste in the payload and see the contents. Useful for API testing and debugging.
