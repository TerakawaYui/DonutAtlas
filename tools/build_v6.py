from pathlib import Path
import csv,json,math,gzip,base64,time,warnings,hashlib,os
import numpy as np
from astropy.io import fits
from astropy.wcs import WCS
from astropy.coordinates import SkyCoord
from astropy.wcs.utils import wcs_to_celestial_frame
from astropy.visualization import ZScaleInterval
from scipy.ndimage import map_coordinates
from PIL import Image
from concurrent.futures import ThreadPoolExecutor
warnings.filterwarnings('ignore', category=Warning)
import argparse
parser=argparse.ArgumentParser();parser.add_argument('--workspace',type=Path,required=True);parser.add_argument('--results',type=Path,required=True);parser.add_argument('--fits',type=Path,required=True);args=parser.parse_args()
ROOT=args.workspace; OUT=ROOT/'DonutAtlas'; RESULTS=args.results; FITS=args.fits
DEST=OUT/'data/v6'; DEST.mkdir(parents=True,exist_ok=True)
(DEST/'sky').mkdir(exist_ok=True);(DEST/'images').mkdir(exist_ok=True)

def wrap(x):return (np.asarray(x)+180)%360-180

def spatial_wcs(header):
    # Use a private 2-D header: spectral/Stokes unit typos must not affect celestial axes.
    import re
    h=header.copy()
    for key in list(h.keys()):
        axis=re.fullmatch(r'(NAXIS|CRPIX|CRVAL|CDELT|CTYPE|CUNIT|CROTA|CNAME|CRDER|CSYER)(\d+)',key)
        matrix=re.fullmatch(r'(PC|CD)(\d+)_(\d+)',key)
        parameter=re.fullmatch(r'(PV|PS)(\d+)_(\d+)',key)
        if axis and int(axis[2])>2:del h[key]
        elif matrix and max(int(matrix[2]),int(matrix[3]))>2:
            if (int(matrix[2])<=2)!=(int(matrix[3])<=2) and float(h[key])!=0:raise ValueError('Celestial/nonspatial WCS coupling requires explicit handling')
            del h[key]
        elif parameter and int(parameter[2])>2:del h[key]
    h['NAXIS']=2;h['WCSAXES']=2
    for axis in [1,2]:
        key=f'CUNIT{axis}';unit=str(h.get(key,'')).strip().upper()
        if unit in ['DEG','DEGREE','DEGREES']:h[key]='deg'
        elif unit in ['RAD','RADIAN','RADIANS']:h[key]='rad'
    return WCS(h).celestial

def native_xy(w,l,b):
    coord=SkyCoord(l=np.asarray(l),b=np.asarray(b),unit='deg',frame='galactic').transform_to(wcs_to_celestial_frame(w))
    return w.world_to_pixel(coord)

def sample(data,w,l,b,scale,zero,blank):
    x,y=native_xy(w,l,b);shape=x.shape;x=x.ravel();y=y.ravel()
    good=np.isfinite(x)&np.isfinite(y)&(x>=0)&(x<=data.shape[1]-1)&(y>=0)&(y<=data.shape[0]-1)
    out=np.full(x.size,np.nan,dtype=np.float32)
    # Gather four neighbors directly: scipy's spline prefilter must never copy a huge FITS plane.
    xx=x[good];yy=y[good];x0=np.floor(xx).astype(int);y0=np.floor(yy).astype(int);x1=np.minimum(x0+1,data.shape[1]-1);y1=np.minimum(y0+1,data.shape[0]-1)
    a=np.asarray(data[y0,x0],dtype=np.float64);b0=np.asarray(data[y0,x1],dtype=np.float64);c=np.asarray(data[y1,x0],dtype=np.float64);d=np.asarray(data[y1,x1],dtype=np.float64)
    if blank is not None:
        for arr in [a,b0,c,d]:arr[arr==blank]=np.nan
    dx=xx-x0;dy=yy-y0
    out[good]=((a*(1-dx)*(1-dy)+b0*dx*(1-dy)+c*(1-dx)*dy+d*dx*dy)*scale+zero).astype(np.float32)
    return out.reshape(shape)

def stats_for(a):
    a=a[np.isfinite(a)]
    if not len(a):raise ValueError('No finite FITS samples')
    lo,hi=ZScaleInterval().get_limits(a)
    if hi<=lo:hi=lo+max(abs(lo)*.01,1e-12)
    med=np.median(a);noise=max(float(np.median(np.abs(a-med))/.67448975),(hi-lo)/100,1e-20)
    return dict(zmin=float(lo),zmax=float(hi),noise=noise)

def tile(data,w,box,width,height,scale,zero,blank,ident,stats):
    target=DEST/'sky'/f'{ident}.bin';meta=target.with_suffix('.json')
    if meta.exists() and target.exists():return json.loads(meta.read_text())
    l,r,b,t=box
    # Samples are located at pixel centers, in the same orientation used by the canvas map.
    xs=r-(np.arange(width)+.5)*(r-l)/width;ys=t-(np.arange(height)+.5)*(t-b)/height
    values=np.empty((height,width),dtype=np.float32)
    for row in range(0,height,64):
        ll,bb=np.meshgrid(xs,ys[row:row+64]);values[row:row+64]=sample(data,w,ll,bb,scale,zero,blank)
    valid=np.isfinite(values);encoded=np.arcsinh(values/stats['noise']);finite=encoded[valid]
    if len(finite):emin=float(finite.min());emax=float(finite.max())
    else:emin=0.;emax=1.
    if emax<=emin:emax=emin+1e-6
    quantized=np.zeros(values.shape,dtype='<u2');quantized[valid]=np.clip(np.rint((encoded[valid]-emin)/(emax-emin)*65534)+1,1,65535).astype(np.uint16)
    payload=gzip.compress(quantized.tobytes(),compresslevel=6,mtime=0)
    target.write_bytes(payload)
    m=dict(id=ident,width=width,height=height,box=list(map(float,box)),lo=emin,hi=emax,path=f'data/v6/sky/{ident}.bin',**stats)
    meta.write_text(json.dumps(m),encoding='utf-8');return m

def dimensions(box,density,limit):
    dx=box[1]-box[0];dy=box[3]-box[2];density=min(density,math.sqrt(limit/max(dx*dy,1e-12)))
    return max(2,math.ceil(dx*density)),max(2,math.ceil(dy*density))

def image(source,ident):
    if not source.exists():return None
    target=DEST/'images'/f'{ident}.webp'
    if not target.exists():
        with Image.open(source) as im:im.convert('RGB').save(target,'WEBP',lossless=True,method=0)
    return f'data/v6/images/{ident}.webp'

def layer_for(family,name):
    return family+'/'+name if family in ['LMC','GLOSTAR'] else family

sources=[];records=[];audit=[];began=time.time()
for index,mp in enumerate(sorted(RESULTS.glob('*/*/manifest.json'))):
    family,name=mp.relative_to(RESULTS).parts[:2];m=json.loads(mp.read_text(encoding='utf-8-sig'));path=FITS/family/Path(m['source_fits']).name;key=f's{index}';layer=layer_for(family,name)
    checkpoint=ROOT/'work'/f'product-{index}.json'
    if checkpoint.exists():
        saved=json.loads(checkpoint.read_text(encoding='utf-8'));sources.append(saved['source']);records.extend(saved['records']);audit.append(saved['audit']);print(f'RESUME {index+1}/167 {family}/{name}',flush=True);continue
    with fits.open(path,memmap=True,do_not_scale_image_data=True,ignore_missing_end=True) as hdus:
        hdu=hdus[m['hdu_index']];header=hdu.header;w=spatial_wcs(header);ny,nx=map(int,m['image_shape']);assert (ny,nx)==(header['NAXIS2'],header['NAXIS1'])
        dtype={8:'u1',16:'>i2',32:'>i4',64:'>i8',-32:'>f4',-64:'>f8'}[header['BITPIX']]
        nonsp=m.get('nonspatial_indices') or [0]*(header['NAXIS']-2);shape=[header[f'NAXIS{ax}'] for ax in range(header['NAXIS'],2,-1)]
        # Some manifests retain leading singleton axes removed from the archived FITS header.
        if len(nonsp)>len(shape):
            extra=nonsp[:len(nonsp)-len(shape)]
            if any(extra):raise ValueError('Nonzero index on missing FITS axis')
            nonsp=nonsp[len(nonsp)-len(shape):] if shape else []
        if len(nonsp)<len(shape):nonsp=[0]*(len(shape)-len(nonsp))+nonsp
        plane=int(np.ravel_multi_index(tuple(nonsp),tuple(shape))) if shape else 0
        offset=hdu.fileinfo()['datLoc']+plane*ny*nx*np.dtype(dtype).itemsize
        if offset+ny*nx*np.dtype(dtype).itemsize>path.stat().st_size:raise ValueError(f'Truncated selected FITS plane: {path}')
        data=np.memmap(path,mode='r',dtype=dtype,offset=offset,shape=(ny,nx));scale=float(header.get('BSCALE',1));zero=float(header.get('BZERO',0));blank=header.get('BLANK')
        edge=np.linspace(0,1,100);px=np.r_[edge*(nx-1),edge*(nx-1),np.zeros(100),np.full(100,nx-1)];py=np.r_[np.zeros(100),np.full(100,ny-1),edge*(ny-1),edge*(ny-1)]
        coord=w.pixel_to_world(px,py).galactic;centre=w.pixel_to_world((nx-1)/2,(ny-1)/2).galactic;cl=float(wrap(centre.l.deg));ls=cl+wrap(coord.l.deg-cl);bs=coord.b.deg;box=[float(np.nanmin(ls)),float(np.nanmax(ls)),float(np.nanmin(bs)),float(np.nanmax(bs))]
        # Leave half a native pixel of padding for the original edge samples.
        pad=float(m['pixel_scale_arcsec'])/3600;box=[box[0]-pad,box[1]+pad,max(-90,box[2]-pad),min(90,box[3]+pad)]
        xx,yy=np.meshgrid(np.linspace(0,nx-1,min(400,nx)).astype(int),np.linspace(0,ny-1,min(400,ny)).astype(int));raw=np.asarray(data[yy,xx],dtype=float)
        if blank is not None:raw[raw==blank]=np.nan
        stats=stats_for(raw*scale+zero)
        tiles=[]
        for level,density,limit in [('low',120,180000),('high',480,1800000)]:
            width,height=dimensions(box,density,limit);tiles.append(tile(data,w,box,width,height,scale,zero,blank,key+'_'+level,stats))
        source=dict(id=family+'/'+name,layer=layer,family=family,name=name,path=str(path),box=box,projection=[header.get('CTYPE1'),header.get('CTYPE2')],shape=[ny,nx],bunit=header.get('BUNIT') or m.get('bunit') or 'unspecified',stats=stats,tiles=tiles)
        cat=mp.parent/'result/catalog.csv';rows=list(csv.DictReader(cat.open(encoding='utf-8-sig',newline=''))) if cat.exists() else []
        rs=[];errors=[]
        # Encode independent diagnostic images concurrently; no FITS/WCS state is shared.
        with ThreadPoolExecutor(max_workers=4) as pool:
            jobs=[]
            for row in rows:
                rank=row['rank'];rid=f'{key}_r{rank}'
                jobs.append(pool.submit(image,mp.parent/'result'/f'rank_{rank}.png',rid))
                jobs.append(pool.submit(image,mp.parent/'result'/f'rank_{rank}_directions.png',rid+'_directions'))
            for job in jobs:job.result()
        for row in rows:
            rank=row['rank'];rid=f'{key}_r{rank}';glon=float(row['fitted_gal_lon_deg']);glat=float(row['fitted_gal_lat_deg']);radius=float(row['fitted_radius_arcsec']);cx0=float(row['fitted_center_x']);cy0=float(row['fitted_center_y'])
            x0,y0=native_xy(w,np.array([glon]),np.array([glat]));err=float(np.hypot(x0[0]-cx0,y0[0]-cy0));errors.append(err)
            if err>1:raise ValueError(f'WCS mismatch {family}/{name} rank={rank}: {err} px')
            targetlon=float(cl+wrap(glon-cl));field=max(radius*16,64*m['pixel_scale_arcsec'])/3600;bb=[targetlon-field/2,targetlon+field/2,glat-field/2,glat+field/2]
            ll,lat=np.meshgrid(np.linspace(bb[1],bb[0],64),np.linspace(bb[3],bb[2],64));st=stats_for(sample(data,w,ll,lat,scale,zero,blank));cut=tile(data,w,bb,256,256,scale,zero,blank,rid,st);cut['detailStats']={k:st[k] for k in ['zmin','zmax']}
            img=image(mp.parent/'result'/f'rank_{rank}.png',rid);directions=image(mp.parent/'result'/f'rank_{rank}_directions.png',rid+'_directions')
            if not img:raise ValueError('Missing PNG '+rid)
            r=dict(id=rid,source=source['id'],layer=layer,product=family,rank=rank,candidate=row.get('candidate_id'),family=row.get('model_family'),origin=str(mp.parent/'result'),fitted_gal_lon_deg=glon,fitted_gal_lat_deg=glat,fitted_radius_arcsec=radius,fitted_radius_px=float(row['fitted_radius_px']),shell_snr=float(row['shell_snr']),scale=m['pixel_scale_arcsec'],scaleSource='manifest',image=img,directions=directions,fitsSource=source['id'],fitsTile=cut,quality=row.get('quality_tier'),coverage=float(row.get('coverage') or 0))
            rs.append(r)
        a=dict(source=source['id'],layer=layer,records=len(rs),max_wcs_error_px=max(errors,default=0),selected_plane=list(nonsp),fits_bytes=path.stat().st_size)
        sources.append(source);records.extend(rs);audit.append(a);checkpoint.write_text(json.dumps(dict(source=source,records=rs,audit=a)),encoding='utf-8')
        del data
    print(f'DONE {index+1}/167 {family}/{name}: {len(rs)} records; {time.time()-began:.1f}s',flush=True)
assert len(sources)==167 and len(records)==1186
layers=[dict(id=k,family=next(s['family'] for s in sources if s['layer']==k),records=sum(r['layer']==k for r in records),sources=sum(s['layer']==k for s in sources)) for k in sorted(set(s['layer'] for s in sources))]
(DEST/'catalog.json').write_text(json.dumps(records),encoding='utf-8');(DEST/'sources.json').write_text(json.dumps(sources),encoding='utf-8');(DEST/'layers.json').write_text(json.dumps(layers),encoding='utf-8')
(DEST/'catalog.js').write_text('const DATA='+json.dumps(records)+';\nconst SOURCES='+json.dumps(sources)+';\nconst LAYERS='+json.dumps(layers)+';',encoding='utf-8')
report=dict(total_records=len(records),source_count=len(sources),layers=layers,max_wcs_error_px=max(a['max_wcs_error_px'] for a in audit),products=audit)
(ROOT/'outputs/v6-validation.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
print('COMPLETE',len(records),'records',len(layers),'layers',flush=True)
