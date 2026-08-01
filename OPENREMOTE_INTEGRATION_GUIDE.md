# 🔗 Complete Guide: Connecting Frigate to OpenRemote

This guide explains how to integrate your Frigate NVR (`192.168.51.72`) with OpenRemote so you can see detections (Person, Weapon, etc.) inside your OpenRemote dashboard.

## 📋 Architecture Overview

1. **Frigate** detects an object (e.g., "Person").
2. **Frigate** publishes a message to **MQTT** (Topic: `frigate/events`).
3. **OpenRemote** (configured as an MQTT Client) listens to this topic.
4. **OpenRemote** updates an **Asset** (e.g., "Camera 1") with the detection status.

---

## 🛠️ Step 1: Verify MQTT Settings

Your system is already set up to share the MQTT broker!

* **Frigate** sends to: `mosquitto:1883` (Internal Docker network)
* **OpenRemote** reads from: `mosquitto:1883` (Internal Docker network)

You don't need to change any files!

---

## 🏗️ Step 2: Create the Asset in OpenRemote

1. **Login to OpenRemote Manager**:
    * URL: `https://localhost` (or `https://192.168.51.72`)
    * User: `admin` / Password: `secret` (or whatever you set)

2. **Go to "Assets"**:
    * Click the **+ (Plus)** button to create a new asset.
    * Name: `Frigate Camera`
    * Type: `ThingAsset` (or just `Thing`)
    * Click **Add**.

3. **Add Attributes**:
    We need attributes to hold the Frigate data.
    * Select your `Frigate Camera` asset.
    * Click **Modify**.
    * Add a new Attribute:
        * **Name**: `personDetected`
        * **Type**: `Integer` (0 or 1)
    * Add another Attribute (Optional):
        * **Name**: `weaponDetected`
        * **Type**: `Integer`

---

## 📡 Step 3: Configure MQTT Agent

You need an "Agent" to link the MQTT detection to your Asset.

1. **Create an Agent**:
    * In Assets, Click **+** -> `AgentLink`.
    * Name: `Frigate MQTT Link`.

2. **Configure the Agent**:
    * **Protocol**: `MQTT`
    * **Host**: `mosquitto` (since it's in the same docker network)
    * **Port**: `1883`
    * **Username/Password**: (Leave empty unless you set one)

3. **Link Attribute to Topic**:
    * Go back to your `Frigate Camera` asset.
    * Edit the `personDetected` attribute.
    * Look for **Configuration** or **Agent Link**.
    * Select your `Frigate MQTT Link`.
    * **Subscription Topic**: `frigate/Hikvision_Cam/person/snapshot` (Checking for snapshots)
        * *Better Topic for State*: `frigate/Hikvision_Cam/person` (Value will be `1` or `0` typically, or payload count).
    * **Value Converter**: You might need to convert the JSON payload to a number.
        * If Frigate sends just the number, great.
        * Typically for events, listen to: `frigate/events`
        * *Simple Setup*: Listen to `frigate/Hikvision_Cam/person` which sends the number of people detected.

---

## 🧪 Step 4: Testing

1. Walk in front of the camera.
2. Check the **Frigate Camera** asset in OpenRemote.
3. The `personDetected` value should change (e.g., from `0` to `1`).

---

## 🧩 Advanced: Creating Rules

Once the data is in OpenRemote, you can create rules.

1. Go to **Rules**.
2. **When**: Asset `Frigate Camera` attribute `personDetected` > `0`.
3. **Then**: Send Notification / Email / Trigger Alarm.

## ❓ Troubleshooting

* **No Data?** Use a tool like **MQTT Explorer** (on your windows PC) to connect to `192.168.51.72:1883` and see what Frigate is strictly sending.
* **Connection Refused?** Check the `docker-compose.yml` to ensure port `1883` is mapped (It is!).
