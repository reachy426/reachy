"""scripts/diag_drums.py — 四件套诊断：逐帧打印 F1–F12 通量峰值、dB 余量、得分与点火。

用法：python scripts/diag_drums.py [--frames 12] [--genre pop]
用来定位「某件鼓不点火」是频段没命中、门限过高还是侧抑制过度。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np

from motion.drum_classify import classify, sensitivity, weights_for
from motion.onsets import BandOnsets
from motion.spectral import BANDS, SpectralBank

RATE=16000; FR=160
def hit(cls, rng, n=FR*6, v=1.0):
    t=np.arange(n)/RATE
    if cls=='kick': x=0.7*np.sin(2*np.pi*70*t)*np.exp(-t*18)+0.15*rng.standard_normal(n)*np.exp(-t*90)
    elif cls=='snare': x=0.32*rng.standard_normal(n)*np.exp(-t*26)+0.35*np.sin(2*np.pi*200*t)*np.exp(-t*30)
    elif cls=='tom': x=0.6*np.sin(2*np.pi*150*t)*np.exp(-t*12)+0.1*rng.standard_normal(n)*np.exp(-t*60)
    else: x=0.22*rng.standard_normal(n)*np.exp(-t*45)
    return (x*v).astype(np.float32)
names=[b[0] for b in BANDS]
w=weights_for('pop')
for cls in ('kick','snare','tom','hat'):
    rng=np.random.default_rng(2)
    bank=SpectralBank(RATE); on=BandOnsets()
    for _ in range(60):
        f0 = bank.update(np.zeros(FR, np.float32))
        on.strengths(f0.flux, sensitivity(w))
    sig=hit(cls,rng)
    print('--',cls)
    for i in range(10):
        f=bank.update(sig[i*FR:(i+1)*FR])
        st=on.strengths(f.flux, sensitivity(w))
        sc=classify(st, f.share, sfm_hi=f.sfm_hi, decay_hi=f.decay_hi, profile=w, sustain=f.sustain)
        top=sorted(zip(names, f.flux), key=lambda kv:-kv[1])[:4]
        db=sorted(zip(names, f.sustain), key=lambda kv:-kv[1])[:4]
        print(f"  f{i} flux_top={[(n,round(float(v),2)) for n,v in top]} db_top={[(n,round(float(v),1)) for n,v in db]} "
              f"st_max={max(st):.2f} sc={ {k:round(float(v),2) for k,v in sc.as_dict().items()} }")
