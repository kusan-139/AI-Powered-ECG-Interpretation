# ECG Research · Invited visitor guide

This website is for educational demonstrations with synthetic recordings. It cannot provide a clinical diagnosis. Do not upload a real patient record, medical history, identity document or other sensitive information.

## Before opening the site

Ask the host for the website address, expected ngrok hostname, a private invitation and an approved ECG test account. The host supplies the sample ECG files separately. All you need is an internet connection and a browser. There is no Docker, ngrok, GitHub or Vercel software to install.

## Sign in

1. Open the Vercel link from the host. Click **Open workspace**. If your host sent a direct HTTPS link ending in `/open`, start there.
2. Check the exact address in the browser. It should change to the ngrok hostname supplied by the host. A free ngrok warning page may appear. Choose **Visit Site** only if you recognize the expected hostname. If there is a browser certificate error or the address is different, close the tab and contact the host.
3. When your browser asks for a username and password, enter `guest` and the private invitation password supplied by the host.
4. On the ECG Research sign-in page enter **your own ECG test account** credentials. The invitation gets you to the sign-in form. Your account determines the features you can use. Contact the host for an approved test account if you do not have one. Do not enter the host's ngrok agent token or submit real credentials for a demonstration.
5. The Patient view gives a simple explanation. Only verified Researcher / Doctor accounts can use the detailed research features. A pending application does not grant those permissions.

## Try a synthetic ECG

Choose the matching dataset and sampling rate. Upload the file exactly as supplied, select CSV and mV where prompted, then request a prediction.

| Sample from the host | Select | Input |
|---|---|---|
| `synthetic-ptbxl-100hz.csv` | PTB-XL, 100 Hz | 10 seconds, 12 leads |
| `synthetic-ptbxl-500hz.csv` | PTB-XL, 500 Hz | 10 seconds, 12 leads |
| `synthetic-mitbih-360hz.csv` | MIT-BIH, 360 Hz | One presegmented 200-sample beat |

Leave optional patient context blank or use only synthetic test values supplied for this demonstration. Avoid submitting test reviews to the shared research queue unless the host specifically arranged a feedback exercise.

## Finish safely

Sign out of ECG Research. Close the entire private browsing session to clear the browser's cached invitation. Do not forward the password or share an ECG account. If the landing page opens but the app does not, tell the host the time and visible error code. Do not send credentials, ECG data or screenshots containing personal information. The host computer must be awake, online and running the tunnel.
