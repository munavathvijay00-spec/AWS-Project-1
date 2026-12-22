"""Optional one-time download. Never sends review data."""
from pathlib import Path
from transformers import AutoTokenizer, AutoModelForSequenceClassification

name='cardiffnlp/twitter-roberta-base-sentiment-latest'
folder=Path(__file__).parent/'roberta'
AutoTokenizer.from_pretrained(name).save_pretrained(folder)
AutoModelForSequenceClassification.from_pretrained(name,use_safetensors=True).save_pretrained(folder,safe_serialization=True)
