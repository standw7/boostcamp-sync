# iOS Shortcut Setup — Boostcamp → Strava Sync

This guide sets up an iOS Shortcut automation that automatically sends your Boostcamp workout data to Strava when you close the Boostcamp app.

## Prerequisites

- iPhone with Boostcamp installed and Apple Health integration enabled
- Boostcamp has write access to Apple Health (Settings → Apple Health → enabled)
- Your phone can reach `boostcamp-sync.homelab` (Tailscale must be active)

## Your API Key

```
6bb99c10fb9407588061c55147f813741b4f3a3fc38f03f9211e037da18aad47
```

## Setup Steps

### 1. Create the Shortcut

1. Open the **Shortcuts** app on your iPhone
2. Tap the **Automation** tab at the bottom
3. Tap **+** (top right) → **Create Personal Automation**
4. Scroll down and tap **App**
5. Select **Boostcamp**
6. Check **Is Closed** (uncheck Is Opened if checked)
7. Set **Run Immediately** (toggle off "Ask Before Running")
8. Tap **Next**

### 2. Add the Actions

Add these actions in order:

#### Action 1: Find Health Samples

1. Tap **Add Action** → search for **Find Health Samples**
2. Configure:
   - **Type**: Workout
   - **Sort by**: Start Date
   - **Order**: Latest First
   - **Limit**: 1

#### Action 2: Get workout duration

1. Add **Get Details of Health Sample**
2. Set to get **Duration** from **Health Samples**

#### Action 3: Store duration

1. Add **Set Variable**
2. Name it `duration`
3. Set to the **Duration** output (this is in minutes)

#### Action 4: Get active calories

1. Add **Get Details of Health Sample**
2. Set to get **Active Energy Burned** from **Health Samples** (from Action 1)

#### Action 5: Store calories

1. Add **Set Variable**
2. Name it `calories`
3. Set to the **Active Energy Burned** output

#### Action 6: Get start date

1. Add **Get Details of Health Sample**
2. Set to get **Start Date** from **Health Samples** (from Action 1)

#### Action 7: Format start date

1. Add **Format Date**
2. Set the input to the **Start Date** output
3. Set format to **Custom**: `yyyy-MM-dd'T'HH:mm:ssZZZZZ`

#### Action 8: Calculate duration in seconds

1. Add **Calculate**
2. Set to: `duration` × 60 (Shortcuts gives duration in minutes, API needs seconds)

#### Action 9: Send to API

1. Add **Get Contents of URL**
2. URL: `http://boostcamp-sync.homelab/api/sync`
3. Method: **POST**
4. Headers:
   - `X-API-Key`: `6bb99c10fb9407588061c55147f813741b4f3a3fc38f03f9211e037da18aad47`
   - `Content-Type`: `application/json`
5. Request Body: **JSON**
   - `duration`: (Calculation Result from Action 8)
   - `calories`: (variable `calories`)
   - `start_date`: (Formatted Date from Action 7)

### 3. Save and Test

1. Tap **Done** to save the automation
2. Do a test Boostcamp workout (even a short one)
3. Close Boostcamp
4. Check Strava — you should see a new "Weight Training" activity

## Troubleshooting

- **Nothing happens when closing Boostcamp**: Make sure "Run Immediately" is on and Boostcamp is selected as the app trigger
- **Network error**: Make sure Tailscale is connected on your phone
- **401 error**: Check the API key matches exactly
- **No workout found**: Make sure Boostcamp has Apple Health write permissions enabled
- **Duplicate skipped**: The API prevents duplicates within a 5-minute window — this is expected if you close/reopen Boostcamp

## How It Works

```
Close Boostcamp → Shortcut fires → Reads latest workout from Apple Health →
Sends duration/calories/start_date to API → API creates Strava activity
```

The activity appears on Strava as "Lifting Session - Feb 23 Morning" (with the appropriate time of day).
