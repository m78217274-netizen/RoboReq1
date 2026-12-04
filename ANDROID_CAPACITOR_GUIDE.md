# RoboReq — Android Capacitor Setup & Build Guide

RoboReq reuses the existing responsive web frontend (`frontend/`) inside an Android native wrapper via **Capacitor**, sharing the exact same **Flask REST API** and **MySQL** database as the web application.

---

## 1. Prerequisites

- **Node.js & npm** (already installed: Node v26+ / npm 10+)
- **Android Studio** (includes Android SDK, Gradle, and an Android Emulator)
- **JDK 17** (bundled with Android Studio)

---

## 2. Configure the Production API URL for Android

Before packaging the Android app, set `frontend/runtime-config.js` to point to your deployed **Google Cloud Run** backend (or run `node scripts/write-config.js` with `ROBOREQ_API_URL` set):

```bash
# PowerShell example:
$env:ROBOREQ_API_URL="https://YOUR-CLOUD-RUN-SERVICE.run.app/api"
node scripts/write-config.js
```

> **Note:** On Android Emulator testing against a local Flask server on your PC, use `http://10.0.2.2:5000/api` (and set `android:usesCleartextTraffic="true"` only for local HTTP emulator debugging; always use HTTPS in production!).

Ensure your Cloud Run `CORS_ORIGINS` includes `https://localhost` and `capacitor://localhost` (Capacitor's WebView origins).

---

## 3. Initialize Capacitor & Add Android Platform

From `C:\Users\Lenovo\Downloads\RoboReq`:

```bash
npm init -y
npm install @capacitor/core @capacitor/cli @capacitor/android
npx cap add android
npx cap sync android
```

`capacitor.config.json` is already configured with:
```json
{
  "appId": "pk.roboreq.app",
  "appName": "RoboReq",
  "webDir": "frontend",
  "server": {
    "androidScheme": "https"
  }
}
```

---

## 4. Open in Android Studio & Build APK

1. Launch Android Studio with the generated project:
   ```bash
   npx cap open android
   ```
2. Wait for Gradle sync to complete.
3. Connect an Android device (USB debugging enabled) or start an Android Virtual Device (AVD).
4. Click **Run ▶** to install and test on the device/emulator, or generate a debug APK via **Build → Build Bundle(s) / APK(s) → Build APK(s)** (output at `android/app/build/outputs/apk/debug/app-debug.apk`).

---

## 5. Android MVP Verification Checklist

1. **Login:** Sign in using Demo Admin or registered credentials against the Cloud Run `/api/login` endpoint.
2. **Project Selection & Dashboard:** Confirm live KPIs and projects load from MySQL.
3. **Requirement Submission:** Submit a new requirement from the Requirements tab and verify it persists in the database (visible on both Web and Android).
4. **Request Tracking:** Check workflow statuses (`Pending analysis`, `Research completed`, `Pending approval`, `Approved`) and mobile drawer navigation at `390px` width.
