"""Avro serialisation through the Schema Registry.

Each message carries a 5-byte header (magic byte + schema id) instead of the
schema itself; readers fetch the schema by id once and cache it.
"""

from __future__ import annotations

from functools import lru_cache

from confluent_kafka.schema_registry import SchemaRegistryClient
from confluent_kafka.schema_registry.avro import AvroDeserializer, AvroSerializer
from confluent_kafka.serialization import MessageField, SerializationContext

from stream.config import get_settings
from stream.contracts import Contract


@lru_cache
def registry() -> SchemaRegistryClient:
    return SchemaRegistryClient({"url": get_settings().schema_registry_url})


class AvroCodec:
    """Encode and decode one contract's values."""

    def __init__(self, contract: Contract) -> None:
        self.contract = contract
        self._ser = AvroSerializer(registry(), contract.schema)
        # No reader schema given: decode with the writer's schema from the registry.
        self._de = AvroDeserializer(registry())

    def encode(self, value: dict) -> bytes:
        ctx = SerializationContext(self.contract.topic, MessageField.VALUE)
        return self._ser(value, ctx)

    def decode(self, data: bytes) -> dict:
        ctx = SerializationContext(self.contract.topic, MessageField.VALUE)
        return self._de(data, ctx)
