# models.py
from datetime import datetime
from sqlalchemy import (
    create_engine, Column, Integer, String, DateTime, Boolean, JSON, Text
)
from sqlalchemy.orm import declarative_base, sessionmaker
import os

DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+psycopg2://postgres:VineTech942@localhost:5432/qr_inventory",
)

engine = create_engine(DATABASE_URL, echo=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
Base = declarative_base()


class Item(Base):
    __tablename__ = "items"

    id = Column(Integer, primary_key=True, index=True)
    prior_2026_item_id = Column(String, index=True)
    item_id = Column(String, nullable=False, unique=True, index=True)

    direct_mother_code = Column(String)
    original_mother_code = Column(String)
    generation = Column(String)
    origin = Column(String)
    variety_name = Column(String)
    variety_code = Column(String)
    clone = Column(String)
    label = Column(String)
    wood_type = Column(String)
    house = Column(String)
    location_row = Column(String)
    row_coordinate = Column(String)
    plant_health_status = Column(String)
    propagation_year = Column(Integer, nullable=True)
    note = Column(Text)


class ItemChange(Base):
    __tablename__ = "item_changes"

    id = Column(Integer, primary_key=True)
    item_id = Column(String, nullable=False, index=True)
    action = Column(String, nullable=False)  # CREATE | UPDATE | DELETE
    changed_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    actor = Column(String, default="unknown")
    changes = Column(JSON, nullable=True)
    is_system = Column(Boolean, default=False)
