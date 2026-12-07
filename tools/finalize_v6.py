from pathlib import Path
import json,base64,gzip,re,csv
import numpy as np
from PIL import Image,ImageChops
from concurrent.futures import ThreadPoolExecutor,as_completed
import argparse
parser=argparse.ArgumentParser();parser.add_argument('--workspace',type=Path,required=True);parser.add_argument('--results',type=Path,required=True);args=parser.parse_args()
ROOT=args.workspace;RESULTS=args.results;repo=ROOT/'DonutAtlas';dest=repo/'data/v6'
records=json.loads((dest/'catalog.json').read_text());sources=json.loads((dest/'sources.json').read_text());layers=json.loads((dest/'layers.json').read_text());report=json.loads((ROOT/'outputs/v6-validation.json').read_text())
assert len(records)==1186 and len(sources)==167 and len(layers)==15
assert len({r["id"] for r in records})==1186 and len({s["id"] for s in sources})==167
assert report['max_wcs_error_px']<1e-6
# Transport conversion preserves every quantized sample exactly while removing base64 overhead.
count=0
for meta in (dest/'sky').glob('*.json'):
    m=json.loads(meta.read_text());path=repo/m['path'];binary=path.with_suffix('.bin');
    if path.suffix=='.bin':payload=path.read_bytes()
    else:
        text=path.read_text();args=json.loads('['+text[text.index('(')+1:text.rindex(')')]+']');assert args[0]==m['id'];payload=base64.b64decode(args[1])
    decoded=gzip.decompress(payload);assert len(decoded)==m['width']*m['height']*2
    
    if path.suffix!='.bin':binary.write_bytes(payload)
    m['path']=str(binary.relative_to(repo)).replace('\\','/');meta.write_text(json.dumps(m),encoding='utf-8');count+=1

def new_paths(obj):
    if isinstance(obj,list):return [new_paths(x) for x in obj]
    if isinstance(obj,dict):return {k:(v[:-3]+'.bin' if k=='path' and isinstance(v,str) and v.startswith('data/v6/sky/') and v.endswith('.js') else new_paths(v)) for k,v in obj.items()}
    return obj
records=new_paths(records);sources=new_paths(sources)
ids={s['id']:s for s in sources};expected={}
for s in sources:
    for t in s['tiles']:
        assert (repo/t['path']).is_file()
for mp in RESULTS.glob('*/*/manifest.json'):
    family,name=mp.relative_to(RESULTS).parts[:2];cat=mp.parent/'result/catalog.csv'
    if cat.exists():
        for row in csv.DictReader(cat.open(encoding='utf-8-sig',newline='')):expected[(family+'/'+name,row['rank'])]=(mp.parent/'result'/('rank_'+row['rank']+'.png'),row)
image_jobs=[];repaired=[]
for r in records:
    assert r['fitsSource']==r['source'] and ids[r['source']]['layer']==r['layer'];original,row=expected[(r['source'],r['rank'])]
    for key in ['fitted_gal_lon_deg','fitted_gal_lat_deg','fitted_radius_arcsec','fitted_radius_px','shell_snr']:assert r[key]==float(row[key]),(r['id'],key)
    assert (repo/r['fitsTile']['path']).is_file()
    image_jobs.append((original,repo/r['image']))
    if r['directions']:image_jobs.append((original.with_name('rank_'+r['rank']+'_directions.png'),repo/r['directions']))

def verify_image(job):
    original,target=job
    with Image.open(original) as im:reference=im.convert('RGB')
    try:
        with Image.open(target) as im:converted=im.convert('RGB')
        match=reference.size==converted.size and ImageChops.difference(reference,converted).getbbox() is None
    except (OSError,ValueError):match=False
    if not match:
        reference.save(target,'WEBP',lossless=True,method=0)
        with Image.open(target) as im:converted=im.convert('RGB')
        assert reference.size==converted.size and ImageChops.difference(reference,converted).getbbox() is None,str(target)
        repaired.append(str(target.relative_to(repo)))
    return True
with ThreadPoolExecutor(max_workers=4) as pool:
    for n,future in enumerate(as_completed([pool.submit(verify_image,job) for job in image_jobs]),1):
        future.result()
        if n%400==0:print('Verified diagnostic images',n,'/',len(image_jobs),flush=True)
(dest/'catalog.json').write_text(json.dumps(records),encoding='utf-8');(dest/'sources.json').write_text(json.dumps(sources),encoding='utf-8');(dest/'catalog.js').write_text('const DATA='+json.dumps(records)+';\nconst SOURCES='+json.dumps(sources)+';\nconst LAYERS='+json.dumps(layers)+';',encoding='utf-8')
(repo/'catalog.json').write_text(json.dumps(records,indent=2),encoding='utf-8');(repo/'sky_manifest.json').write_text(json.dumps(dict(sources=sources,layers=layers),indent=2),encoding='utf-8')
report.update(transport='gzip binary / little-endian uint16',tile_count=count,lossless_result_images_verified=len(records),result_fields_match_original=True,lossless_diagnostic_images_verified=len(image_jobs),repaired_interrupted_images=repaired)
(ROOT/'outputs/v6-validation.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
(repo/'数据核验.json').write_text(json.dumps({k:v for k,v in report.items() if k!='products'},indent=2),encoding='utf-8');(repo/'WCS位置核验.json').write_text(json.dumps(report['products'],indent=2),encoding='utf-8')
for checkpoint in (ROOT/'work').glob('product-*.json'):
    checkpoint.write_text(json.dumps(new_paths(json.loads(checkpoint.read_text()))),encoding='utf-8')
print('COMPLETE: verified',len(records),'results and',count,'binary tiles',flush=True)
