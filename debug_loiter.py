from playhouse.sqlite_ext import SqliteExtDatabase
from peewee import Model, CharField, FloatField, TextField, BooleanField, fn
import datetime

db = SqliteExtDatabase('/config/frigate.db')

class ReviewSegment(Model):
    id = CharField(primary_key=True)
    camera = CharField()
    start_time = FloatField()
    end_time = FloatField(null=True)
    severity = CharField()
    data = TextField()
    class Meta:
        database = db
        table_name = 'reviewsegment'

before = datetime.datetime.now().timestamp()
after = before - 24*3600
q = (ReviewSegment
     .select()
     .where(
        (ReviewSegment.start_time < before)
        & ((ReviewSegment.end_time.is_null(True)) | (ReviewSegment.end_time > after))
        & (ReviewSegment.severity == 'loitering')
     )
     .order_by(ReviewSegment.start_time.desc()))
rows = list(q)
print('loitering last24h:', len(rows))
for r in rows:
    print(r.severity, r.camera, r.id, round((before-r.start_time)/60,1), 'min ago')

print('--- counts by severity ---')
for row in ReviewSegment.select(ReviewSegment.severity, fn.COUNT(ReviewSegment.id).alias('c')).where(
    (ReviewSegment.start_time < before) & ((ReviewSegment.end_time.is_null(True)) | (ReviewSegment.end_time > after))
).group_by(ReviewSegment.severity):
    print(row.severity, row.c)
