"""Language-first editorial layers and rule-based prose checks."""
import re
from .logic import AppError, require

LAYERS=(('language','语言表达'),('narrative','人物与场景'),('continuity','事实与衔接'))
CATEGORY_LAYERS={
    'language':'language','style':'language','repetition':'language',
    'character':'narrative','structure':'narrative','narrative':'narrative',
    'continuity':'continuity','logic':'continuity','knowledge':'continuity',
    'meaning':'continuity','timeline':'continuity','evidence':'continuity',
}
CATEGORY_ALIASES={
    '语言':'language','语言表达':'language','文风':'style','风格':'style','重复':'repetition',
    '人物':'character','人物描写':'character','人物与场景':'narrative','人物场景':'narrative','叙事':'narrative','结构':'structure',
    '事实与衔接':'continuity','事实衔接':'continuity','衔接':'continuity','连续性':'continuity',
    '逻辑':'logic','认知':'knowledge','语义':'meaning','时间线':'timeline','证据':'evidence',
}


def normalized_category(value):
    """Only merge explicit labels when every label belongs to the same layer."""
    if not isinstance(value,str):return None
    def single(label):
        label=label.strip().casefold()
        return label if label in CATEGORY_LAYERS else CATEGORY_ALIASES.get(label)
    category=single(value)
    if category:return category
    parts=re.split(r'[/／、,，|｜&＆+＋;；]|或',value)
    categories=[single(part) for part in parts]
    if len(categories)>1 and all(categories):
        layers={CATEGORY_LAYERS[category] for category in categories}
        if len(layers)==1:return layers.pop()
    return None


def validate_categories(output,reconcile=False):
    adjustments=[]
    if reconcile:output.pop('category_adjustments',None)
    for index,item in enumerate(output['issues']):
        original=item.get('category')
        category=normalized_category(original) if reconcile else original
        if not isinstance(category,str) or category not in CATEGORY_LAYERS:
            raise AppError('INVALID_MODEL_OUTPUT','审核问题需要归入语言、人物场景或事实衔接的明确类别。',502,retryable=True,
                           details={'review_validation':{'kind':'issue_category','path':'issues[%s].category'%index,'value':original,'allowed_categories':list(CATEGORY_LAYERS)}})
        if category!=original:adjustments.append({'path':'issues[%s].category'%index,'issue_index':index,'original':original,'corrected':category})
    for adjustment in adjustments:output['issues'][adjustment['issue_index']]['category']=adjustment['corrected']
    if adjustments:output['category_adjustments']=adjustments


def issue_layer(item):
    return CATEGORY_LAYERS.get(item.get('category'),'continuity')


def exact_terms(rule):
    return list(dict.fromkeys(term.strip() for term in re.split(r'[,，;；\n]+',str(rule.get('term') or '')) if term.strip()))


def validate_layers(output, reconcile=False):
    layers=output.get('layers')
    require(isinstance(layers,dict) and set(layers)=={key for key,_ in LAYERS},'INVALID_MODEL_OUTPUT','审核报告需分别提供语言、人物与场景、事实与衔接三层结果。',502)
    issues=output['issues']
    validate_categories(output,reconcile)
    adjustments=[]
    if reconcile:output.pop('consistency_adjustments',None)
    for key,label in LAYERS:
        layer=layers[key]
        require(isinstance(layer,dict) and isinstance(layer.get('passed'),bool) and isinstance(layer.get('summary'),str) and bool(layer['summary'].strip()),'INVALID_MODEL_OUTPUT',label+'审核结果不完整。',502)
        hard=sum(issue_layer(i)==key and i['severity']=='must_fix' for i in issues)
        if reconcile and hard and layer['passed']:
            adjustments.append({'path':'layers.'+key+'.passed','original':True,'corrected':False,'must_fix_count':hard})
            layer['passed']=False
        if layer['passed']!=(not hard):
            raise AppError('INVALID_MODEL_OUTPUT',label+'的结论应与本层明确的必改问题一致；待复核和可选建议单独列出。',502,retryable=True,
                           details={'review_validation':{'kind':'review_conclusion','path':'layers.'+key+'.passed','reported':layer['passed'],'must_fix_count':hard}})
    hard_total=sum(i['severity']=='must_fix' for i in issues)
    if reconcile and hard_total and output['passed']:
        adjustments.append({'path':'passed','original':True,'corrected':False,'must_fix_count':hard_total})
        output['passed']=False
    if output['passed']!=all(layers[key]['passed'] for key,_ in LAYERS):
        raise AppError('INVALID_MODEL_OUTPUT','整体审核结论与分层结果不一致。',502,retryable=True,
                       details={'review_validation':{'kind':'review_conclusion','path':'passed','reported':output['passed'],'must_fix_count':hard_total}})
    if adjustments:output['consistency_adjustments']=adjustments


def ordered_issues(issues):
    order={key:i for i,(key,_) in enumerate(LAYERS)}
    return sorted(issues,key=lambda item:order[issue_layer(item)])


def review_layers(issues,model=None):
    """Retain legacy reports without claiming they separately checked each layer."""
    source=(model or {}).get('layers') or {}
    result=[]
    for key,label in LAYERS:
        rows=[i for i in issues if issue_layer(i)==key and i.get('resolution','open')=='open']
        hard=sum(i['severity']=='must_fix' for i in rows);layer=source.get(key)
        result.append({'id':key,'label':label,'priority':len(result)+1,'checked':bool(layer),'passed':(bool(layer.get('passed')) and not hard) if layer else None,'summary':layer.get('summary','') if layer else '本报告未单列本层模型结论。','issue_count':len(rows),'must_fix_count':hard,'review_count':sum(i['severity']=='review' for i in rows),'optional_count':sum(i['severity']=='optional' for i in rows)})
    return result
