from sqlalchemy.orm import Session
from app.core.database import get_engine
from app.models.phase10 import RecognitionDraft
from app.models.phase2 import RecognitionTask
from app.models.phase11_schedule import LiveTaskSchedule
from sqlalchemy import select,func
import json
e=get_engine()
with Session(e) as db:
 for model in [RecognitionDraft,RecognitionTask,LiveTaskSchedule]:
  print(model.__tablename__,db.scalar(select(func.count()).select_from(model)))
