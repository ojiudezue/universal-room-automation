"""Outdoor camera hand-off counts from `entity|epoch|state` rows (camera_handoff_probe.sql). Read-only.
Run: ssh <house> "sqlite3 -readonly /config/home-assistant_v2.db" < camera_handoff_probe.sql > rows.txt; python3 -I camera_handoff_probe.py rows.txt"""
import bisect as b
import collections
import sys
ev=collections.defaultdict(list);last={}
for l in open(sys.argv[1]):
    e,t,s=l.strip().split('|');e=e[14:].replace('_person_detected','').replace('_camera','')
    if s=='on' and last.get(e)!='on': ev[e].append(float(t))
    last[e]=s
cams=sorted(ev,key=lambda c:-len(ev[c]));allt=[t for v in ev.values() for t in v];T=max(allt)-min(allt)
print({c:len(ev[c]) for c in cams},round(T/86400,1),'days')
# nearest-next onset: for each onset at A, was there a B onset within W after; compare with same-hour shifted by +-1..3 days control
def hits(A,B,lo,hi,sh=0):
    return sum(1 for t in ev[A] if (i:=b.bisect_right(ev[B],t+sh+lo))<len(ev[B]) and ev[B][i]<=t+sh+hi)
rows=[]
for i,A in enumerate(cams):
  for B in cams[i+1:]:
    n=hits(A,B,2,90)+hits(B,A,2,90); sim=hits(A,B,-2,2)
    ctl=sum(hits(A,B,2,90,k*86400)+hits(B,A,2,90,k*86400) for k in(-3,-2,-1,1,2,3))/6
    gaps=sorted(ev[B][j]-t for t in ev[A] if (j:=b.bisect_right(ev[B],t+2))<len(ev[B]) and ev[B][j]-t<=90)+sorted(ev[A][j]-t for t in ev[B] if (j:=b.bisect_right(ev[A],t+2))<len(ev[A]) and ev[A][j]-t<=90)
    gaps.sort();m=min(len(ev[A]),len(ev[B]))
    rows.append((n/(ctl+1),A,B,n,round(ctl,1),sim,round(n/m,2),round(gaps[len(gaps)//2]) if gaps else None))
print('lift | pair | n(2-90s) | control | same-instant(+-2s) | n/min | median gap s')
for r in sorted(rows,key=lambda r:-r[3]): print(round(r[0],1),r[1],'-',r[2],*r[3:])
# first-hop only: consecutive distinct cameras
seq=sorted((t,c) for c in ev for t in ev[c]);cc=collections.Counter()
for (t,c),(u,d) in zip(seq,seq[1:]):
    if c!=d and u-t<=90: cc[tuple(sorted((c,d)))]+=1
print('consecutive',cc.most_common())
