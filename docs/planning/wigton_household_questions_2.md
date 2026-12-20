# Wigton smart-home setup: round 2

Dec 20, 2026

Thank you for the first answers. The house automation is now on at Wigton, starting with the back hallway rooms (lights there turn **off** when a room empties; nothing turns on by itself yet). This short round covers the garage, phones, alerts and a few things we could not settle. “Not sure” is a fine answer.

## 1. Garage

You asked whether the garage can recognize your car, open as you arrive, close as you leave, and be shut by a set time every day. It can, but MyQ no longer works with our system, so we will fit a small controller wired to the opener. Your remotes and wall button keep working.

1. How many garage doors, and what brand and model is each opener? A photo of the label on the motor unit (on the ceiling) is perfect. What color is the “learn” button on it (yellow, purple, red/orange)?
2. Which cars use the garage, and who drives each?
3. Daily close: by what time should the garage always be shut (for example 9 pm)? Every day, or only on school/work nights?
4. If the garage is left open and nobody is in it, how many minutes until it closes by itself: 5, 10, or 15? (It never closes while someone is in the garage; the door’s own safety beam also stays in charge.)
5. Opening as you arrive: should this be just for you at first, then others once you trust it? It will only open when your phone shows you are **driving** toward home **and** your car is confirmed (for example your phone is connected to the car’s Bluetooth, or the camera sees the car). What is your car’s Bluetooth name as it shows on your phone?
6. If the door opens for you and nobody comes into the house within a few minutes, it will close again and send an alert. Is that OK?
7. Is there a camera that sees the driveway or the garage door from outside? Which one?

## 2. Phones and locations

8. Which phone does each person use (Android or iPhone, and roughly which model)?
9. For the house to show “where” someone is (for example “at school”, “at work”, a street address), each person installs the Home Assistant app on their phone, signs in with their own account (we will send the details), and allows location “all the time”. Who is OK with this?
10. Who should be able to see the addresses? Our suggestion: only Omonele. Others see just home or away.

### For Omonele: getting everyone’s phone set up (about 5 minutes per phone)

Do this with each person who agreed in question 9 (Chinenye, Kelechi, Grandma, anyone else). Each phone must sign in as **its owner**, never as you: a phone signed in as you makes the house think you are wherever that phone is.

1. **Install** the **Home Assistant** app from the Google Play Store (the icon is a blue house).
2. **Open it at home, on the home Wi-Fi.** It should find the house by itself. If it does not, ask Oji for the house address to type in.
3. **Sign in with that person’s own login.** Chinenye and Kelechi already have one. Grandma’s login is new. Each person’s username and password is in the “Logins” tab of the shared Google Doc (not in this repo copy). Change the password after the first sign-in if you like.
4. **Name the phone** when the app asks (for example “Kelechi Phone”).
5. **Allow everything the app asks for:** location set to **“Allow all the time”** (not “only while using the app”), notifications, and nearby devices/Bluetooth.
6. **Keep it running in the background:** in the phone’s Settings → Apps → Home Assistant → Battery, choose **Unrestricted** (or turn off battery optimization). Otherwise Android stops it and the house loses track.
7. **Turn on background location inside the app:** in the app, Settings → Companion app → Manage sensors → **Background location** → on.
8. **Keep Bluetooth on.** It is what tells the house which room someone is in; it keeps working alongside the app.
9. **Text Oji when a phone is done.** He links it to that person in the house. The person’s place (for example “at school”) then shows on the home screen within a few minutes of them leaving the house.

## 3. Alerts

11. Alerts come to me for this first week, then move to Omonele on Dec 27. Besides the Home Assistant app, which second channel would you like: **Pushover** (a simple, reliable alerts app; our recommendation) or **WhatsApp**?
12. Quiet hours are 11 pm to 5 am (only urgent alerts get through). Still right?

## 4. Lights

13. Downstairs: should lights turn **on** when someone walks into a downstairs room in the dark? Which rooms: all of them, or only hallways, laundry, gym and guest bedroom?
14. Grandma’s room stays out of automatic lights-off for now. Is that what she prefers?

## 5. Cameras and visitors

15. Does the camera at the back by the gym look at a door people use to come in?
16. Regular visitors (cleaners, gardeners, tutors, deliveries): who comes, which days, and roughly what times? We use this to avoid alerts for expected visits.

## 6. Switch walk

17. Please send the written list from the switch walk (a photo is fine). From the house’s records, these rooms look like they were skipped: **Study, Down Guest bedroom and its hallway, Grandma’s room, Formal Dining, Living Room**. If so, a 5-minute walk of just those rooms would finish it: press each switch once, write the room and the time.

## 7. The new home screen

18. Please open the new home screen on a phone and a tablet (“URA Wigton” in the Home Assistant menu) and tell us what is missing, confusing or wrong. Screenshots help.
