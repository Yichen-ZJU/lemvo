import os
os.environ['OMP_NUM_THREADS']='1'; os.environ['OPENBLAS_NUM_THREADS']='1'; os.environ['MKL_NUM_THREADS']='1'
import numpy as np,json
from scipy.ndimage import gaussian_filter
from sklearn.model_selection import train_test_split
from sklearn.svm import SVC
from sklearn.metrics import accuracy_score

def load(p):
 a=np.loadtxt(p,delimiter=',',dtype=np.float32);return a[:,:64],a[:,64].astype(int)
def blur(X,s):return np.asarray([gaussian_filter(x.reshape(8,8),sigma=s,mode='nearest').ravel() for x in X],dtype=np.float32)
X,y=load('data/optdigits.tra');Xt,Xv,yt,yv=train_test_split(X,y,test_size=.2,random_state=42,stratify=y)
Xa=np.concatenate([Xt,blur(Xt,.4),blur(Xt,1.2)]); ya=np.tile(yt,3)
m=SVC(C=10,gamma='scale').fit(Xa,ya)
results=[]
for s in [.5,.8,1.1]:
 p=m.predict(blur(Xv,s));results.append({'sigma':s,'accuracy':float(accuracy_score(yv,p)),'errors':int((p!=yv).sum()),'pred':p.tolist()})
res={'method':'RBF-SVM + multiscale blurred augmentation (sigma 0.4,1.2)','dev_n':len(yv),'dev_by_sigma':results}
json.dump(res,open('outer-dev.json','w'),indent=2);print(json.dumps(res))
