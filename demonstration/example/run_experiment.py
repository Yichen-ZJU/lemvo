"""Reproduce the UCI optical-digit blur-robustness demo (CPU, single-thread)."""
import os
os.environ['OMP_NUM_THREADS']='1'; os.environ['OPENBLAS_NUM_THREADS']='1'; os.environ['MKL_NUM_THREADS']='1'; os.environ['NUMEXPR_NUM_THREADS']='1'
import json
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from scipy.ndimage import gaussian_filter
from sklearn.model_selection import train_test_split
from sklearn.svm import SVC
from sklearn.metrics import accuracy_score, confusion_matrix

SEED=42

def load(path):
    a=np.loadtxt(path,delimiter=',',dtype=np.float32)
    return a[:,:64],a[:,64].astype(int)
def blur(X,sigma):
    return np.stack([gaussian_filter(row.reshape(8,8),sigma=sigma,mode='nearest').ravel() for row in X]).astype(np.float32)
def model(X,y):
    return SVC(C=10,gamma='scale').fit(X,y)
def metrics(y,p):
    return {'accuracy':float(accuracy_score(y,p)),'errors':int(np.sum(y!=p)),'n':len(y),'confusion_matrix':confusion_matrix(y,p).tolist()}

X,y=load('data/optdigits.tra'); Xtr,Xdev,ytr,ydev=train_test_split(X,y,test_size=.2,random_state=SEED,stratify=y)
# Development-only iteration and outer-loop scale robustness comparison.
baseline=model(Xtr,ytr); baseline_dev=metrics(ydev,baseline.predict(blur(Xdev,.8)))
inner=model(np.concatenate([Xtr,blur(Xtr,.8)]),np.tile(ytr,2)); inner_dev=metrics(ydev,inner.predict(blur(Xdev,.8)))
outer_X=np.concatenate([Xtr,blur(Xtr,.4),blur(Xtr,1.2)]); outer_y=np.tile(ytr,3)
outer=model(outer_X,outer_y)
dev_robust={str(s):metrics(ydev,outer.predict(blur(Xdev,s))) for s in (.5,.8,1.1)}
single_robust={str(s):metrics(ydev,inner.predict(blur(Xdev,s))) for s in (.5,.8,1.1)}
# After selecting multiscale on development only, evaluate baseline and final once on official test split.
Xt,yt=load('data/optdigits.tes'); Xtb=blur(Xt,.8)
pb=baseline.predict(Xtb); pf=outer.predict(Xtb)
test={'blur_sigma':.8,'baseline':metrics(yt,pb),'final_multiscale':metrics(yt,pf),'final_confusion_matrix':confusion_matrix(yt,pf).tolist()}
results={'dataset':'UCI Optical Recognition of Handwritten Digits','features':'64 block-count values reshaped to 8x8; gaussian_filter(mode=nearest)','split':{'source_train_rows':len(X),'train_rows':len(ytr),'development_rows':len(ydev),'official_test_rows':len(yt),'seed':SEED,'development_fraction':.2},'protocol':'Gaussian blur is simulated on the 8x8 feature grid. Dev split is stratified from optdigits.tra; optdigits.tes was not used for method selection.','methods':{'baseline':'RBF-SVM C=10 gamma=scale, original training features','inner':'same SVM, original plus sigma=0.8 blurred training examples','final':'same SVM, original plus sigma=0.4 and 1.2 blurred training examples'},'development':{'baseline_sigma_0.8':baseline_dev,'inner_sigma_0.8':inner_dev,'inner_by_blur_sigma':single_robust,'final_by_blur_sigma':dev_robust},'official_test':test,'selection_reason':'Mean dev accuracy across sigma .5/.8/1.1: multiscale %.4f versus single-scale %.4f; multiscale is markedly better at sigma 1.1, though lower at nominal sigma .8.'%(np.mean([v['accuracy'] for v in dev_robust.values()]),np.mean([v['accuracy'] for v in single_robust.values()]))}
json.dump(results,open('results.json','w'),indent=2)
# English-labelled comparison plot.
fig,axs=plt.subplots(1,2,figsize=(10,4.2))
labels=['Baseline','Single-scale','Multi-scale']; vals=[baseline_dev['accuracy'],inner_dev['accuracy'],dev_robust['0.8']['accuracy']]
axs[0].bar(labels,vals,color=['#8da0cb','#66c2a5','#fc8d62']);axs[0].set_ylim(.85,1.0);axs[0].set_ylabel('Development accuracy');axs[0].set_title('Matched blur (sigma=0.8)');axs[0].tick_params(axis='x',rotation=15)
ss=[.5,.8,1.1];axs[1].plot(ss,[single_robust[str(s)]['accuracy'] for s in ss],marker='o',label='Single-scale');axs[1].plot(ss,[dev_robust[str(s)]['accuracy'] for s in ss],marker='o',label='Multi-scale');axs[1].set_ylim(.85,1.0);axs[1].set_xlabel('Gaussian blur sigma');axs[1].set_ylabel('Development accuracy');axs[1].set_title('Blur-strength robustness');axs[1].legend()
fig.tight_layout();fig.savefig('comparison.png',dpi=160);plt.close(fig)
# Show representative final errors using feature grids (not original pixels).
wrong=np.flatnonzero(pf!=yt)[:8]
fig,axs=plt.subplots(len(wrong),2,figsize=(4.8,max(2.0,1.35*len(wrong))),squeeze=False)
if len(wrong)==0: wrong=np.array([0]);axs=np.asarray([axs])
for row,i in enumerate(wrong):
    axs[row,0].imshow(Xt[i].reshape(8,8),cmap='gray_r',vmin=0,vmax=16)
    axs[row,1].imshow(Xtb[i].reshape(8,8),cmap='gray_r',vmin=0,vmax=16)
    axs[row,0].set_ylabel('True %d'%yt[i],rotation=0,labelpad=28,fontsize=9)
    axs[row,1].set_ylabel('Pred %d'%pf[i],rotation=0,labelpad=28,fontsize=9)
    for ax in axs[row]:ax.set_xticks([]);ax.set_yticks([])
axs[0,0].set_title('Original 8x8 features',fontsize=10);axs[0,1].set_title('Blur sigma=0.8',fontsize=10)
fig.suptitle('Official test errors (up to 8 examples)',fontsize=12);fig.tight_layout(rect=[0,0,1,.98],h_pad=.45);fig.savefig('examples.png',dpi=160);plt.close(fig)
print(json.dumps({'dev_baseline':baseline_dev['accuracy'],'dev_inner':inner_dev['accuracy'],'test_baseline':test['baseline']['accuracy'],'test_final':test['final_multiscale']['accuracy'],'test_n':len(yt)}))
