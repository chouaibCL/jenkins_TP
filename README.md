# Run in order — all four developers do this after cloning
python -m venv .venv && .venv\Scripts\activate 
pip install -r requirements.txt
cp .env.example .env # then fill in your local DB credentials
python manage.py tailwind install # downloads Node packages
python manage.py migrate
python manage.py seed_data
python manage.py createsuperuser # optional
# In terminal 1:
python manage.py tailwind start
# In terminal 2:
python manage.py runserver
new edits by amri
