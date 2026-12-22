"""Generate upload fixtures from training-partition beat templates. Run from repository root."""
import json
from pathlib import Path

import numpy as np
import wfdb
from scipy.signal import butter, find_peaks, resample_poly, sosfiltfilt, windows

from src.data.partitions import MITBIH_CATALOG, mitbih_partition, mitbih_subject
from src.data.signal_contract import MITBIH_LEADS, PTBXL_LEADS
from src.study.paired import read_array


OUT = Path(__file__).resolve().parent


def save_csv(name, rate, leads, samples):
    times = np.arange(len(samples)) / rate
    np.savetxt(OUT / name, np.column_stack((times, samples)), delimiter=",",
               fmt=["%.9f"] + ["%.6f"] * len(leads), comments="",
               header="time_s," + ",".join(leads))


def ptbxl(rng):
    templates, patients = [], set()
    with Path("prepared/paired-v1/examples.jsonl").open() as stream:
        for row in map(json.loads, stream):
            if not (row["paired"] and row["partition"] == "train" and row["target"] == [0,0,0,1,0]):
                continue
            if row["patient_id"] in patients:
                continue
            wave = read_array(row["sources"]["500"], 500)
            ii = sosfiltfilt(butter(3, [5,28], fs=500, btype="bandpass", output="sos"), wave[:,1])
            peaks, _ = find_peaks(ii, distance=260, prominence=max(.16, .40*np.max(ii)))
            rr = np.diff(peaks)
            if len(rr) < 6 or not (310 <= np.median(rr) <= 540) or np.std(rr)/np.mean(rr) > .12:
                continue
            beats = [wave[p-125:p+220] for p in peaks if 125 <= p <= len(wave)-220]
            if len(beats) < 5:
                continue
            beats = np.stack(beats)
            beats -= np.median(beats[:,:22], axis=1, keepdims=True)
            templates.append(np.median(beats, axis=0))
            patients.add(row["patient_id"])
            if len(templates) == 16:
                break
    if len(templates) != 16:
        raise ValueError("Expected 16 distinct training subjects with stable beats")
    # Generate new timings and amplitudes using the cross-subject morphology.
    beat = np.median(templates, axis=0)[:,[0,1,6,7,8,9,10,11]]
    beat *= windows.tukey(len(beat), .16)[:,None]
    t = np.arange(5000)/500
    signal = np.zeros((len(t),8))
    center = -0.30
    while center < 10.3:
        source_index = (t-center)*500/rng.uniform(.98,1.02) + 125
        gain = rng.uniform(.94,1.06)
        for ch in range(8):
            signal[:,ch] += gain*np.interp(source_index, np.arange(len(beat)), beat[:,ch], left=0, right=0)
        center += .84 + .022*np.sin(2*np.pi*.23*center) + rng.normal(0,.008)
    signal += .012*np.sin(2*np.pi*.24*t[:,None] + rng.uniform(-.5,.5,8))
    signal += rng.normal(0,.0015,signal.shape)
    i, ii = signal[:,:2].T
    twelve = np.column_stack((i, ii, ii-i, -(i+ii)/2, i-ii/2, ii-i/2, signal[:,2:]))
    save_csv("synthetic-ptbxl-500hz.csv",500,PTBXL_LEADS,twelve)
    save_csv("synthetic-ptbxl-100hz.csv",100,PTBXL_LEADS,resample_poly(twelve,1,5,axis=0,padtype="line"))


def mitbih(rng):
    templates, subjects = [], set()
    for record in sorted(MITBIH_CATALOG):
        subject = mitbih_subject(record)
        if mitbih_partition(record) != "train" or subject in subjects:
            continue
        source = str(Path("data/mitbih") / record)
        header = wfdb.rdheader(source)
        if header.fs != 360 or not set(MITBIH_LEADS).issubset(header.sig_name):
            continue
        channels = [header.sig_name.index(lead) for lead in MITBIH_LEADS]
        if any(header.units[ch] != "mV" for ch in channels):
            continue
        wave, _ = wfdb.rdsamp(source, channels=channels, sampto=360*120)
        ann = wfdb.rdann(source,"atr",sampto=len(wave)-1)
        beats = [wave[p-100:p+100] for p,s in zip(ann.sample,ann.symbol)
                 if s == "N" and 100 <= p <= len(wave)-100 and np.isfinite(wave[p-100:p+100]).all()]
        if len(beats) < 8:
            continue
        beats = np.stack(beats)
        beats -= np.median(beats[:,:15],axis=1,keepdims=True)
        templates.append(np.median(beats,axis=0))
        subjects.add(subject)
        if len(templates) == 6:
            break
    if len(templates) != 6:
        raise ValueError("Expected six training subjects with MLII and V1 beats")
    beat = np.average(templates,axis=0,weights=rng.uniform(.8,1.2,len(templates)))
    beat = 1.04*beat + rng.normal(0,.0015,beat.shape)
    save_csv("synthetic-mitbih-360hz.csv",360,MITBIH_LEADS,beat)


if __name__ == "__main__":
    random = np.random.default_rng(20261212)
    ptbxl(random)
    mitbih(random)
