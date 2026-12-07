Follow these rules for the schema:

1. Use JSON Schema draft 2020-12. Keep "$schema": "https://json-schema.org/draft/2020-12/schema" at the root.
2. Every object schema has "type": "object" and "additionalProperties": false. That includes the root, nested objects and objects inside arrays. List every property under "properties".
3. Only widen the schema. Everything the earlier schema accepted has to stay valid.
4. Never add a property to "required". Properties that are new are optional.
5. Never narrow a type. When a value has another type than the schema allows, allow both, for example "type": ["integer", "string"]. Allow null values with "null" in the list of types.
6. Describe array items with "items". When items differ from each other, make the item schema accept all of them, for example by listing the properties of all items or by using "anyOf".
7. Describe structure and types only. Don't add "format", "pattern", "enum", "const", "minimum", "maximum", "minLength", "maxLength", "minItems", "maxItems" or similar constraints based on the values you see.
8. Don't use "$ref", "$defs" or "definitions". Write nested schemas inline.
9. Change as little as possible: keep the parts of the schema that don't need to change as they are.

Answer with the complete new schema, serialised as a JSON string, in "json_schema". Explain shortly what you changed in "explanation".
