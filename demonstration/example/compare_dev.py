import os
os.environ['OMP_NUM_THREADS']='1'; os.environ['OPENBLAS_NUM_THREADS']='1'; os.environ['MKL_NUM_THREADS']='1'
import numpy as np
from scipy.ndimage import gaussian_filter
from sklearn.model_selection import train_test_split
from sklearn.svm import SVC
from sklearn.metrics import accuracy_score

def ld(p):
 a=np.loadtxt(p,delimiter=',',dtype=np.float32);return a[:,:64],a[:,64].astype(int)
def bl(X,s):return np.asarray([gaussian_filter(x.reshape(8,8),s,mode='nearest').ravel() for x in X])
X,y=ld('data/optdigits.tra');Xt,Xv,yt,yv=train_test_split(X,y,test_size=.2,random_state=42,stratify=y)
mods={}
for k,ss in [('single',[.8]),('multi',[.4,1.2])]:
 Xa=np.concatenate([Xt]+[bl(Xt,s) for s in ss]); yy=np.tile(yt,len(ss)+1);mods[k]=SVC(C=10,gamma='scale').fit(Xa,yy)
for s in [.5,.8,1.1]:print(s,{k:round(accuracy_score(yv,m.predict(bl(Xv,s))),6) for k,m in mods.items()})
