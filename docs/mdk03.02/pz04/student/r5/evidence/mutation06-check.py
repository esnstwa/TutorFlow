import sys,json,platform,importlib.metadata as m
from app.auth.schemas import RegisterRequest
from app.users.schemas import UserCreate
from pydantic import ValidationError
from pydantic.networks import MAX_EMAIL_LENGTH
email="a@example.com"
cases={"plain":email,"outer_spaces":" "+email+" ","raw_at_limit":" "*(MAX_EMAIL_LENGTH-len(email))+email,"raw_over_limit":" "*(MAX_EMAIL_LENGTH+1-len(email))+email,"invalid_type":123}
rows=[]
for cls in [UserCreate,RegisterRequest]:
 for name,value in cases.items():
  payload=dict(email=value,password="Example123",password_confirmation="Example123",first_name="Анна",role="student")
  try:
   obj=cls.model_validate(payload); outcome={"ok":True,"email":obj.email}
  except ValidationError as e:
   outcome={"ok":False,"errors":[{"loc":x["loc"],"type":x["type"],"message":x["msg"]} for x in e.errors()]}
  rows.append(dict(model=cls.__name__,case=name,raw_length=len(value) if isinstance(value,str) else None,result=outcome))
print(json.dumps(dict(python=platform.python_version(),pydantic=m.version("pydantic"),email_validator=m.version("email-validator"),max_email_length=MAX_EMAIL_LENGTH,rows=rows),ensure_ascii=False))
