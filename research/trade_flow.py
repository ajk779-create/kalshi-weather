import sys,json; sys.path[:0]=['/Users/arunkarthikeyan/kalshi-weather/research','/Users/arunkarthikeyan/kalshi-weather']
import pandas as pd, numpy as np; from calibration import event_t
S='/private/tmp/claude-501/s/006093297339/scratchpad/'; pd.set_option('display.width',200,'display.max_rows',200)
d=pd.read_pickle(S+'flow.pkl'); d=d[d.res.isin(['yes','no'])].copy(); d['y']=(d.res=='yes').astype(int); d['s']=d.ticker.str.split('-').str[0]
info={s['ticker']:s for s in json.load(open(S+'series.json'))['series']}; d['cat']=d.s.map(lambda s:info.get(s,{}).get('category')); d['mk']=d.s.map(lambda s:'maker' in info.get(s,{}).get('fee_type','')); d['mult']=d.s.map(lambda s:float(info.get(s,{}).get('fee_multiplier') or 1))
buy=d.taker=='yes'; d['taker_pnl']=np.where(buy,d.y-d.p,d.p-d.y)-.07*d.mult*d.p*(1-d.p); d['maker_pnl']=np.where(buy,d.p-d.y,d.y-d.p)-np.where(d.mk,.0175,0)*d.mult*d.p*(1-d.p)
d['maker_side']=np.where(buy,'maker sells YES','maker buys YES'); d['mprice']=np.where(buy,1-d.p,d.p); d['band']=pd.cut(d.mprice,[0,.1,.3,.5,.7,.9,1]); d['late']=d.close>='2026-11-27T05'
def line(n,g,c='maker_pnl'):
    if g.event.nunique()<40: return
    m,t,e=event_t(g[c],g.event); a=g[~g.late][c].mean(); b=g[g.late][c].mean(); print(f'{n:52s} {m:+.4f} t={t:+.2f} ev={e:5d} halves {a:+.3f} {b:+.3f}')
print(len(d),'trades, each trade weighted equally'); line('all makers',d); line('all takers',d,'taker_pnl')
for c,g in d.groupby('cat'): line(f'makers {c}',g)
print(); 
r=[]
for k,g in d.groupby(['cat','maker_side','band'],observed=True):
    if g.event.nunique()<60: continue
    a,b=g[~g.late],g[g.late]
    if min(a.event.nunique(),b.event.nunique())<25: continue
    x=event_t(a.maker_pnl,a.event); y=event_t(b.maker_pnl,b.event); r.append((*map(str,k),x[2],x[0],x[1],y[2],y[0],y[1]))
r=pd.DataFrame(r,columns='cat side band e1 p1 t1 e2 p2 t2'.split()); f=r[(r.p1>0)&(r.t1>1.5)]; print(len(r),'cells;',len(f),'pass half 1; half 2 average',round(f.p2.mean(),4)); print(f.sort_values('t2',ascending=False).round(3).to_string())
r=[]
for s,g in d.groupby('s'):
    a,b=g[~g.late],g[g.late]
    if min(a.event.nunique(),b.event.nunique())<20: continue
    x=event_t(a.maker_pnl,a.event); y=event_t(b.maker_pnl,b.event); r.append((s,x[2],x[0],x[1],y[2],y[0],y[1]))
r=pd.DataFrame(r,columns='s e1 p1 t1 e2 p2 t2'.split()); f=r[(r.p1>0)&(r.t1>1.5)]; print(len(r),'series;',len(f),'pass half 1; half 2 average',round(f.p2.mean(),4)); print(f.sort_values('t2',ascending=False).round(3).to_string())
