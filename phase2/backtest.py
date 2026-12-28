"""Fit candidate models and compare them on rolling-origin folds."""
import argparse
import json
from datetime import datetime, timedelta
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from phase2.features import calendar, data_digest, features, read_candidates, verify_coverage

MODELS = ('weekly_naive', 'lightgbm', 'ols')
SEED = 2026


def matrix(frame):
    t = frame.hour.dt
    hour = t.hour * (2*np.pi/24)
    day = t.dayofweek * (2*np.pi/7)
    return pd.DataFrame({'constant': 1., 'lag168': frame.lag_168h.astype(float),
                         'hour_sin': np.sin(hour), 'hour_cos': np.cos(hour),
                         'weekday_sin': np.sin(day), 'weekday_cos': np.cos(day),
                         'holiday': frame.us_federal_holiday.astype(float),
                         'zone': frame.zone_id.astype(float)}, index=frame.index)


def history(con, start, end):
    con.register('hour_calendar', calendar(start,end))
    return con.execute('''WITH agg AS (SELECT zone_id,date_trunc('hour',pickup_datetime) AS hour,count(*) AS trips
            FROM eligible WHERE pickup_datetime >= ? AND pickup_datetime < ? GROUP BY ALL), dense AS (
          SELECT z.zone_id, h.hour,h.us_federal_holiday,h.dst_gap,h.dst_repeat,
                 CASE WHEN NOT (h.dst_gap OR h.dst_repeat) THEN coalesce(trips,0) END AS actual
          FROM zones z CROSS JOIN hour_calendar h LEFT JOIN agg a USING(zone_id,hour)
        ) SELECT *,lag(actual,168) OVER (PARTITION BY zone_id ORDER BY hour) AS lag_168h
          FROM dense ORDER BY zone_id,hour''',[start,end]).df()


def model_errors(frame):
    rows=[]
    bands = frame.hour.dt.hour // 6
    slices=[('overall','all',frame)]
    slices += [('zone_group',str(k),v) for k,v in frame.groupby('borough',dropna=False)]
    slices += [('hour_band',f'{6*k:02d}:00–{6*k+5:02d}:59',v) for k,v in frame.groupby(bands)]
    for group,label,sub in slices:
        demand=sub.actual.sum()
        base=(sub.actual-sub.weekly_naive).abs().mean()
        for model in MODELS:
            ae=(sub.actual-sub[model]).abs()
            rows.append({'group':group,'segment':label,'model':model,'rows':len(sub),'mae':float(ae.mean()),
                         'wape':float(ae.sum()/demand) if demand else None,'loses_to_baseline_mae':bool(ae.mean()>base+1e-12)})
    return rows


def run_metrics(row):
    """The MLflow metrics of one overall score row. A fold with no demand has a wape of None, and
    mlflow.log_metrics refuses a None, which stopped the whole backtest after the model was fitted;
    such a metric is left out and the run still records its mae and row count."""
    values = {'mae': row['mae'], 'wape': row['wape'], 'scored_rows': row['rows']}
    return {k: v for k, v in values.items() if v is not None}


def run(args):
    import lightgbm as lgb
    import mlflow
    import statsmodels.api as sm

    args.output.mkdir(parents=True,exist_ok=False)
    paths=sorted((args.root/'data/clean').glob('*.parquet'))
    look=args.root/'data/raw/taxi_zone_lookup.csv'
    origins=[datetime.fromisoformat(s) for s in ('2025-02-24','2025-04-14','2025-07-14','2025-12-01')]
    # A plain assert is skipped under `python -O`, and then a missing month would be zero-filled
    # into the features as if no taxi had run; check the partitions with a real error.
    verify_coverage(paths,datetime(2025,1,1),datetime(2026,1,1))
    params={'seed':SEED,'n_estimators':48,'max_depth':6,'num_leaves':25,'learning_rate':0.12,
            'random_state':SEED,'n_jobs':2,'verbosity':-1,'deterministic':True,'force_col_wise':True}
    model_params={k:v for k,v in params.items() if k!='seed'}
    evidence=[]
    data_version=data_digest(paths+[look]); mlflow.set_tracking_uri('sqlite:///'+str((args.output/'mlflow.db').resolve()))
    exp=mlflow.create_experiment('FleetSense model comparison',artifact_location=(args.output/'artifacts').resolve().as_uri())
    with duckdb.connect() as con:
        con.execute('SET threads=2')
        count=read_candidates(con,paths,look)
        con.execute('CREATE TEMP VIEW eligible AS SELECT * FROM trips')
        for i,origin in enumerate(origins):
            end=origin+timedelta(days=7)
            h=history(con,origin-timedelta(days=49),origin)
            train=h.dropna(subset=['actual','lag_168h'])
            if train.empty or train.hour.max()>=origin:
                raise ValueError(f'fold {origin.date()}: training rows must all come before the origin')
            x=matrix(train); y=train.actual
            features(con,origin=origin,coverage_start=datetime(2025,1,1))
            future=con.execute('SELECT * FROM forecast_features ORDER BY zone_id,hour').df()
            actual=history(con,origin,end)[['zone_id','hour','actual']]
            future=future.merge(actual,on=['zone_id','hour'],validate='one_to_one')
            good=future.lag_168h.notna() & ~future.dst_gap & ~future.dst_repeat
            future['weekly_naive']=future.lag_168h.where(good)
            keep = [name for name in x if name == 'constant' or x[name].nunique() > 1]
            x = x[keep]
            pred=matrix(future.loc[good])[keep]; trend=sm.OLS(y,x).fit()
            tree=lgb.LGBMRegressor(**model_params).fit(x,y)
            future.loc[good,'ols']=np.maximum(trend.predict(pred),0.)
            future.loc[good,'lightgbm']=np.maximum(tree.predict(pred),0.)
            err=model_errors(future.loc[good & future.actual.notna()])
            fold={'origin':origin.isoformat(),'training_max_time':train.hour.max().isoformat(),
                  'training_rows':len(train),'score':err}
            evidence.append(fold)
            work=args.output/f'fold-{i+1}'; work.mkdir()
            tree.booster_.save_model(str(work/'lightgbm.txt'))
            (work/'ols.json').write_text(json.dumps({'params':trend.params.to_dict(),'predictors':list(x.columns)},indent=2))
            (work/'scores.json').write_text(json.dumps(fold,indent=2))
            (work/'weekly_naive.json').write_text(json.dumps({'strategy':'seasonal_naive','lag_hours':168,'time_basis':'NY civil'},indent=2))
            sources={'weekly_naive':'weekly_naive.json','lightgbm':'lightgbm.txt','ols':'ols.json'}
            fold['run_ids']={}
            for r in [row for row in err if row['group']=='overall']:
                model=r['model']
                with mlflow.start_run(experiment_id=exp,run_name=f'rerun-{model}-fold-{i+1}') as run:
                    details={'weekly_naive': {'lag_hours':168}, 'lightgbm':model_params,
                             'ols':{'predictors':','.join(x.columns),'solver':'pinv'}}
                    mlflow.log_params({'data_version':data_version,'policy':'accepted-candidate','time_basis':'NY civil',
                                       'training_max_time':fold['training_max_time'],'origin':fold['origin'],
                                       'seed':SEED,'model_family':model,**details[model]})
                    mlflow.log_metrics(run_metrics(r))
                    mlflow.log_artifact(str(work/sources[model]),'model')
                    mlflow.log_artifact(str(work/'scores.json'),'evaluation')
                    fold['run_ids'][model]=run.info.run_id
            print(origin.date(),[(r['model'],round(r['mae'],4)) for r in err if r['group']=='overall'],flush=True)
    (args.output/'comparison.json').write_text(json.dumps({'data_sha256':data_version,'input_rows':count,
                                                          'seed':SEED,'folds':evidence},indent=2)+'\n')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=Path.cwd())
    parser.add_argument('--output',type=Path,required=True)
    run(parser.parse_args())
