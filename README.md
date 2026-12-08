<div align="center">

# TrustICU

**Intelligent ICU Deterioration Prediction & Clinical Decision Support System**

A multi-hospital ICU dashboard that streams live bedside vitals and predicts each patient's risk of in-hospital death with explainable deep learning, calibrated, with uncertainty ranges, and secured for small hospitals.

![Python](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-backend-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-TypeScript-61DAFB?logo=react&logoColor=black)
![PyTorch](https://img.shields.io/badge/PyTorch-GRU%20%2B%20attention-EE4C2C?logo=pytorch&logoColor=white)
![LightGBM](https://img.shields.io/badge/LightGBM-SHAP-2f6f57)
![Tests](https://img.shields.io/badge/tests-37%20passing-43d14b)

**AUROC 0.786** (vs 0.595 for the NEWS2 clinical score) on 11,816 ICU patients from PhysioNet 2012

[▶ Watch the 3-minute demo video](https://girinath11.github.io/TrustICU/) · [Screenshots](#screenshots) · [Results](#results-at-a-glance) · [Run it](#quick-start)

![TrustICU demo](docs/images/demo.gif)

</div>

> **Research prototype. Not a medical device.** Patients are replayed from open research datasets (PhysioNet/CinC Challenge 2012 by default, or the MIMIC-IV demo), and the hospitals and staff are fictional. Nothing here may guide real care.

## Why

ICU patients often show warning signs in their vitals and labs hours before they deteriorate, but bedside alarms are noisy and simple scores like NEWS2 miss many of them. TrustICU turns the same monitor stream into a calibrated, explained risk estimate that a small hospital can run on one ordinary server, with each hospital's data isolated and encrypted.

## Highlights

- **Live monitoring.** A simulator replays real ICU stays as bedside monitors; readings stream to the dashboard over WebSockets and are scored as they arrive.
- **Deep learning risk model.** Logistic regression, LightGBM, a GRU and a GRU with temporal attention, combined into a calibrated ensemble that beats NEWS2 by +0.19 AUROC and doubles AUPRC (0.395 vs 0.189).
- **Explainable and honest.** Top risk drivers from TreeSHAP, the hours the attention model focused on, each model's own vote, and a likely range from 5 seeds per model.
- **Built for clinicians.** Bed cards, alerts with named sign-off, printable shift handover, care notes, roles for admins, doctors and nurses.
- **Monitored in production.** Input drift (PSI) against training data and live accuracy on finished stays.
- **Secure multi-tenant design.** 10 hospitals on one server, per-hospital AES-256-GCM encryption of patient identifiers, TOTP two-factor sign-in, account lockout, HMAC-sealed audit log, time-limited vendor support access.

## Results at a glance

5-fold cross-validation grouped by patient on PhysioNet/CinC Challenge 2012 (11,816 patients, 135,533 scored windows, 1,681 in-hospital deaths). 95% confidence intervals by patient bootstrap.

| Score | AUROC (95% CI) | AUPRC (95% CI) |
| --- | --- | --- |
| **Ensemble (live)** | **0.786** (0.776 to 0.796) | **0.395** (0.376 to 0.415) |
| LightGBM | 0.777 (0.767 to 0.786) | 0.380 (0.361 to 0.398) |
| GRU + attention | 0.775 (0.765 to 0.784) | 0.380 (0.361 to 0.402) |
| GRU | 0.776 (0.767 to 0.786) | 0.377 (0.359 to 0.396) |
| Logistic regression | 0.734 (0.723 to 0.744) | 0.327 (0.309 to 0.346) |
| NEWS2 baseline | 0.595 (0.584 to 0.605) | 0.189 (0.179 to 0.200) |

<p>
<img src="docs/images/result-rocpr.jpg" width="49%" alt="ROC and precision-recall curves">
<img src="docs/images/result-calib.jpg" width="49%" alt="Calibration of the live model">
</p>

## Tech stack

| Layer | Tools |
| --- | --- |
| Backend | Python, FastAPI, SQLAlchemy, WebSockets, SQLite or PostgreSQL |
| Machine learning | PyTorch (GRU, temporal attention), LightGBM, scikit-learn, SHAP, NumPy serving (no PyTorch needed at runtime) |
| Frontend | React, TypeScript, Vite, Recharts |
| Security | AES-256-GCM envelope encryption, JWT, bcrypt, TOTP 2FA, HMAC audit seals |
| Deployment | One-click Windows launcher, Docker Compose |

## Screenshots

| | |
| --- | --- |
| ![Dashboard](docs/images/dashboard.jpg) Dashboard | ![ICU beds](docs/images/beds.jpg) Live ICU beds |
| ![Patient](docs/images/patient.jpg) Patient risk with drivers and range | ![Risk model](docs/images/model.jpg) Model comparison |
| ![Alerts](docs/images/alerts.jpg) Alerts with sign-off | ![Handover](docs/images/handover.jpg) Shift handover |
| ![Monitoring](docs/images/monitoring.jpg) Drift and live accuracy | ![Security](docs/images/security.jpg) Security centre |

## Quick start

**Windows, one click:** install Python 3.11+ from [python.org](https://www.python.org/downloads/) (tick "Add python.exe to PATH"), download `TrustICU-windows.zip` from the [latest release](../../releases/latest), extract it and double-click `start-windows.bat`. The first run downloads the open PhysioNet data (about 20 MB), installs packages and builds the demo in about 10 minutes; then open http://localhost:8000 and sign in with any demo account (password `trusticu-demo`).

Developers and Docker: see [Run it locally](#run-it-locally-developers) and [Run it with Docker](#run-it-with-docker) below.

## Project

B.Tech (ECE) honors project by **Girinath A**, Karunya Institute of Technology and Sciences, supervised by Dr. Thusnavis Bella Mary I.

## What it does

- **10 demo hospitals, one login each.** Every account belongs to one hospital, and every query is filtered by it. Hospital A cannot see Hospital B's patients, alerts or live feed. The hospitals, staff and patient names are fictional.
- **Roles.** Administrators, doctors and nurses. Everyone sees patients, signs off alerts by name, writes care notes and prints handovers; only administrators manage staff accounts, alert settings and the audit log.
- **Dashboard home.** Stat cards (ICU patients, high-risk patients, open alerts, average NEWS2), a 24 h ward risk chart, bed occupancy, alerts and ward vitals trends, and the admitted patient list. A patient search sits in the top bar.
- **ICU beds.** A card per bed with live heart rate, SpO2, blood pressure, respiratory rate and temperature, the mortality risk and the NEWS2 score. Out-of-range values flash red; cards can be sorted by risk.
- **Patient page.** Details, diagnoses, labs, 24 h vital charts that update live, the risk with a likely range, each model's estimate, the hours the attention model focused on, the top 3 factors pushing the risk up (SHAP values), and care team notes.
- **Alerts.** Raised when a vital crosses a limit (for example SpO2 below 88%), when NEWS2 rises to 7 or more, or when risk rises above the hospital's threshold. Administrators edit all limits on the Settings page. Critical alerts pop up on screen; signed-off alerts keep who signed them off.
- **Handover.** A printable shift report for the whole ward (sorted by risk) or one patient: vitals, risk and its 6 h change, drivers, open alerts and recent notes.
- **Risk model page.** Five models compared with NEWS2 by 5-fold cross-validation: AUROC and AUPRC with 95% confidence intervals, ROC and precision-recall curves, calibration and a threshold table.
- **Monitoring.** Input drift against the training data (population stability index for the risk score and 8 key inputs) and live accuracy on stays that have ended.
- **Audit log.** Sign-ins, opened patient records, sign-offs, notes, handovers and every settings or account change.

## Security

TrustICU is built to run in two ways, and the same code covers both:

- **A big hospital, on its own server (on-premise).** The server sits inside the hospital network and the hospital holds the master key. Set `TRUSTICU_DEPLOYMENT=on_premise`.
- **Many small clinics on one shared server (default).** Every clinic is a separate tenant: each request is filtered by its clinic, and each clinic's patient data is encrypted with its own key.

What is built in:

- **Encryption at rest.** Patient MRNs and names, and authenticator secrets, are encrypted with AES-256-GCM using a separate data key per hospital. Data keys are stored only wrapped by a master key that is never in the database (`backend/keys/master.key`, created on first run, or the `TRUSTICU_MASTER_KEY` environment variable). A copied database or backup shows only ciphertext. `python -m app.crypto rotate` moves to a new master key. Back the key file up: without it the identifiers cannot be read.
- **Two-factor sign-in (TOTP)** with any authenticator app, set up on the Security page with a QR code. A hospital can require it for administrators.
- **Account lockout** after 5 wrong passwords for 15 minutes, with failed sign-ins and lockouts in the audit log and an Unlock button for admins.
- **Password policy** for new passwords: at least 10 characters, letters plus a number or symbol, not a common password or the email name. Everyone can change their own password.
- **Idle sign-out** of shared ward screens after a time each hospital sets (15 minutes by default).
- **Tamper-evident audit log.** Each entry is sealed with an HMAC when it is written; "Check seals" finds any entry edited in the database. Admins can export the log as CSV with each row's seal.
- **Vendor support access only by invitation.** A hospital admin grants a time-limited, read-only code; the support engineer sees that hospital only, every page they open is audited, and the admin can revoke it at any time.
- **Browser protections**: content security policy, no framing, no MIME sniffing, no caching of API answers, and HSTS when `TRUSTICU_HTTPS=1`.

Existing installs upgrade themselves on the next start: the new tables are created, existing patient identifiers are encrypted, and existing audit entries are sealed.

## How it fits together

```
Monitor simulator ──readings──▶ Backend (FastAPI) ──WebSocket──▶ Dashboard (React)
 (replays dataset stays)            │  login, ingest, scoring, alerts
                                  ▼
                              Database (SQLite locally, PostgreSQL in Docker)

ICU dataset ──▶ ml/train.py ──▶ models/ (LightGBM, GRU, attention, logreg + meta.json) ──loaded by──▶ Backend
```

- `backend/app/` FastAPI app. `clinical.py` holds the admit, ingest and scoring logic; `features.py` is the one feature builder used by both training and live scoring, so they cannot drift apart.
- `backend/simulator/` plays MIMIC stays as live monitors. It also acts as the hospital's admission feed: when a patient is discharged or dies, the bed empties and a new patient is admitted two monitor-hours later.
- `backend/ml/train.py` benchmarks and trains all models; `ml/deep.py` holds the PyTorch GRU models. Serving runs the GRUs in numpy (`app/sequence_model.py`), so the API does not need PyTorch.
- `frontend/` React + TypeScript + Vite, charts with Recharts.

Bedside devices send JSON to `POST /api/device/readings` with their hospital's `X-Device-Key`. A real monitor gateway (HL7 or vendor protocol) would post the same JSON, so swapping the simulator for real devices only replaces the simulator.

## Easiest: one click on Windows

Needs only Python 3.11 or newer from [python.org](https://www.python.org/downloads/) (tick "Add python.exe to PATH" during setup).

1. Download `TrustICU-windows.zip` from the [latest release](../../releases/latest) and extract it.
2. Double-click `start-windows.bat`.
3. The first run downloads the PhysioNet 2012 data, installs packages and builds the demo, which takes about 10 minutes. After that it starts in seconds. The dashboard opens at http://localhost:8000.

The release zip includes the built dashboard in `backend/static/`. From a git checkout, build it once with `cd frontend && npm install && npm run build`, then copy `frontend/dist` to `backend/static`.

## Run it locally (developers)

Needs Python 3.11+ and Node 20+.

```bash
# backend
cd backend
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m ml.download_physionet2012   # fetches the open PhysioNet 2012 files into data/physionet2012/raw
python -m ml.convert_physionet2012 # unpacks them into CSVs (about 4 minutes, once)
python -m app.seed                 # creates trusticu.db: 10 hospitals, 80 patients (about 2 minutes)
                                   # python -m app.seed --hospitals 2 for a quicker, smaller demo
uvicorn app.main:app --port 8000

# monitor simulator (second terminal, same venv)
cd backend
python -m simulator.run --speed 60   # 1 real second = 1 minute of monitor time

# dashboard (third terminal)
cd frontend
npm install
npm run dev                          # open http://localhost:5173
```

Demo accounts use the password `trusticu-demo`. Each hospital has `admin@`, `doctor@` and `nurse@` accounts at its own domain, for example `nurse@citygeneral.demo`. The login page has a picker for all of them; set `TRUSTICU_DEMO_LOGINS=0` to hide it.

| Hospital | Domain |
| --- | --- |
| City General Hospital | citygeneral.demo |
| Riverside Medical Center | riverside.demo |
| Lakeview Regional Hospital | lakeview.demo |
| Northgate University Hospital | northgate.demo |
| Sunrise Community Hospital | sunrise.demo |
| Hillcrest Medical Center | hillcrest.demo |
| Harbor Point Hospital | harborpoint.demo |
| Meadowbrook General | meadowbrook.demo |
| Silver Valley Health | silvervalley.demo |
| Oakridge Memorial Hospital | oakridge.demo |

Each hospital replays different patients from the dataset, with their real age and sex. Each hospital also gives patients its own record numbers.

`python -m app.seed` resets the database. Run it again whenever you want a fresh demo.

## Run it with Docker

```bash
docker compose up --build
```

Open http://localhost:8080. This starts PostgreSQL, the API, the simulator and the dashboard, and seeds the demo on first start. Set `SIM_SPEED` to change the replay speed and `TRUSTICU_JWT_SECRET` to a real secret outside a demo.

## Data

TrustICU reads a dataset folder with six CSV files (`icustays`, `admissions`, `vitals`, `labs`, `diagnoses_icd`, `d_icd_diagnoses`) and a `dataset.json` that names the prediction target. It picks the first that exists:

1. `TRUSTICU_DATA_DIR`, if set.
2. `backend/data/physionet2012/`: the [PhysioNet/CinC Challenge 2012](https://physionet.org/content/challenge-2012/1.0.0/) set, the default. 11,836 ICU stays with 1,689 in-hospital deaths, open access with no login. The raw files are not stored in this repository: `python -m ml.download_physionet2012` fetches `set-a/b/c.tar.gz` and `Outcomes-a/b/c.txt` from PhysioNet into `data/physionet2012/raw/`, and `python -m ml.convert_physionet2012` turns them into the CSVs.
3. `backend/data/mimic_demo/`: the MIMIC-IV demo, about 100 patients.

What the 2012 set changes:

- **Target: death later in the same hospital stay**, not within 24 hours. The set records survival only in whole days, so a 24 h label would be guesswork. The MIMIC data keeps the 24 h target, and every page labels the risk by whichever target the live model was trained on.
- Each record covers the first 48 hours in the ICU, so a replayed stay lasts up to 48 monitor-hours. Patients who die later in hospital leave the monitor at 48 h, and the monitoring page still counts them as deaths.
- SpO2 exists only as arterial SaO2 (sparse), hemoglobin is estimated from hematocrit (HCT / 3), and there are no diagnosis codes.

## The model

| | |
| --- | --- |
| Target | Set by the dataset: in-hospital death (PhysioNet 2012) or in-hospital death within 24 h (MIMIC) |
| Input | Last 24 h of 7 vitals and the latest of 7 labs. Tabular models get hourly summaries (latest, mean, min, max, variability, trend, hours measured), shock index and hours since admission; the GRUs read the 24 hourly values in order |
| Models | Logistic regression, LightGBM, GRU, GRU with temporal attention, and an ensemble (mean of LightGBM, GRU and attention). Each is Platt-calibrated on out-of-fold predictions |
| Evaluation | 5-fold cross-validation grouped by patient; 95% intervals by patient bootstrap; NEWS2 as the baseline |
| Live model | The best AUPRC among models with AUROC of at least 0.6 |
| Uncertainty | 5 copies of each model trained with different seeds; the range shown is their 10th to 90th percentile |
| Explanations | TreeSHAP contributions from LightGBM, attention weights from the attention model |

Results on PhysioNet 2012 (11,816 patients, 135,533 windows every 4 h, 1,681 patients who died in hospital):

| Score | AUROC (95% CI) | AUPRC (95% CI) |
| --- | --- | --- |
| Ensemble (live) | 0.786 (0.776 to 0.796) | 0.395 (0.376 to 0.415) |
| LightGBM | 0.777 (0.767 to 0.786) | 0.380 (0.361 to 0.398) |
| GRU + attention | 0.775 (0.765 to 0.784) | 0.380 (0.361 to 0.402) |
| GRU | 0.776 (0.767 to 0.786) | 0.377 (0.359 to 0.396) |
| Logistic regression | 0.734 (0.723 to 0.744) | 0.327 (0.309 to 0.346) |
| NEWS2 baseline | 0.595 (0.584 to 0.605) | 0.189 (0.179 to 0.200) |

A random score would get an AUPRC of 0.143 (the share of positive windows). Windows start 4 hours after admission, when little is known yet, so these numbers are lower than the challenge's own results, which score once at 48 h. NEWS2 is handicapped here because the set has almost no pulse-oximetry SpO2. The seeded hospitals start with a 30% alert threshold, which flags about 10% of scored hours and catches about a third of deaths.

On the MIMIC-IV demo (98 patients, 11 deaths, 24 h target) the same pipeline gave ensemble AUROC 0.63 against NEWS2 0.72: far too few deaths to learn from.

Retraining needs PyTorch: `pip install -r requirements-train.txt`, then `python -m ml.train`. On PhysioNet 2012 it takes about 45 minutes on a 4-core laptop CPU; `--cache` reuses the built windows, and `--stride`/`--epochs` trade accuracy for speed.

### Training on full MIMIC-IV

1. Get credentialed access on [PhysioNet](https://physionet.org/content/mimiciv/) (CITI training plus the data use agreement).
2. Produce the same six files as `backend/data/mimic_demo/` from the full tables, plus a `dataset.json` with `"target": "24h"`. Item ids: vitals from `icu/chartevents` (heart rate 220045, SpO2 220277, respiratory rate 220210, systolic BP 220179, diastolic BP 220180, temperature 223762, FiO2 223835); labs from `hosp/labevents` (creatinine 50912, hemoglobin 50811, potassium 50822, sodium 50824, glucose 50809, lactate 50813, platelets 51265).
3. `TRUSTICU_DATA_DIR=/path/to/full python -m ml.train`, then restart the backend.

## Tests

```bash
cd backend && python -m pytest
```

They cover NEWS2 scoring, the feature builder (same features from minute and hourly data, no look-ahead), login, device keys, hospital isolation, live scoring with ranges and model votes, alerts and custom limits, roles and staff management, sign-off, notes, handover, the drift statistics and the WebSocket feed.

## Data and licence notes

`backend/data/physionet2012/raw/` is filled with the [PhysioNet/CinC Challenge 2012](https://physionet.org/content/challenge-2012/1.0.0/) data (Silva I, Moody G, Scott DJ, Celi LA, Mark RG. Predicting In-Hospital Mortality of ICU Patients: The PhysioNet/Computing in Cardiology Challenge 2012. Comput Cardiol 2012;39:245-248), released under the Open Data Commons Attribution License v1.0.

`backend/data/mimic_demo/` is derived from the [MIMIC-IV Clinical Database Demo](https://physionet.org/content/mimic-iv-demo/), released under the Open Data Commons Open Database License. Dates in MIMIC are shifted into the future by design, and the 2012 records have no dates at all; the simulator moves each stay onto today's clock.

## Licence

Code: MIT (see [LICENSE](LICENSE)). Data keeps its own licence, above.
