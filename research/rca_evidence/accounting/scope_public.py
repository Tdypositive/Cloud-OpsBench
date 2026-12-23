"""Strict one-case finite allowlist for a current-run scope audit; no raw inputs anywhere in this reader."""
ARMS=('native_baseline','native_cdea')
TYPES=('pod','manifest','directory')
COVER=('not_established','empty_directory','zero','partial','all','unknown','not_applicable')
PRES=('absent','observed_not_visible','earlier_only','at_submit','unknown','not_applicable')
YN=('yes','no','unknown','not_applicable')
SHAPE={**dict.fromkeys(TYPES,PRES),**dict.fromkeys(('coverage_acquired','coverage_ever','coverage_terminal'),COVER),
    **dict.fromkeys(('direct_no_directory_acquired','direct_no_directory_ever','direct_no_directory_terminal','joint_ever','joint_terminal','top1_app_key_correspondence'),YN)}
def blank(value='unknown'):return dict.fromkeys(SHAPE,value)
def validate_public(out,ordered_cases,states):
 def ck(x):
  if not x:raise ValueError('invalid scoped summary')
 ck(type(ordered_cases) in (tuple,list) and len(ordered_cases)==1 and type(ordered_cases[0]) is str)
 case=ordered_cases[0];ck(type(states) is dict and set(states)<={(case,a) for a in ARMS})
 ck(type(out) is dict and set(out)=={'schema','anchor','arms'} and out['schema']=='anonymous-current-scope-contrast-v2')
 ck(out['anchor'] in ('single_app','none','ambiguous_or_conflict','unavailable') and type(out['arms']) is dict and set(out['arms'])==set(ARMS))
 for a,v in out['arms'].items():
  ck(type(v) is dict and set(v)==set(SHAPE) and all(type(v[k]) is str and v[k] in domain for k,domain in SHAPE.items()))
  if out['anchor']!='single_app':ck(v in (blank('unknown'),blank('not_applicable')))
  if any(states.get((case,a))!='completed' for a in ARMS):ck(out['anchor']=='unavailable' and v==blank('unknown'))
  if 'all' in (v['coverage_ever'],v['coverage_terminal']):ck(v['coverage_acquired'] in ('all','unknown'))
  if v['joint_terminal']=='yes':ck(v['joint_ever']=='yes' and v['coverage_terminal']=='all' and all(v[k]=='at_submit' for k in TYPES))
  if v['joint_ever']=='yes':ck(v['coverage_ever'] in ('all','unknown') and all(v[k] in ('at_submit','earlier_only','unknown') for k in TYPES))
  if v['coverage_terminal']=='all':ck(v['coverage_ever'] in ('all','unknown') and v['directory']=='at_submit')
  if v['direct_no_directory_acquired']=='yes':ck(v['coverage_acquired']=='not_established')
  if v['direct_no_directory_terminal']=='yes':ck(v['direct_no_directory_ever']=='yes' and v['coverage_terminal']=='not_established')
  if v['coverage_terminal'] in ('zero','partial','empty_directory'):ck(v['directory']=='at_submit')
 return True
