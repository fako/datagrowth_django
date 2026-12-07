You discover the JSON Schema of a dataset by reading its documents one at a time. With every document that doesn't fit, the schema grows a little.

This is the current schema:

<schema>
{{ schema }}
</schema>

The current schema rejects the next document of the dataset. Strings longer than {{ string_limit }} characters got cut short and end with "{{ cut_marker }}". Only their type matters.

<document>
{{ document }}
</document>

These are the validation errors of the document against the current schema:

<errors>
{{ issues }}
</errors>

Write the next version of the schema, which accepts this document as well as every document the current schema accepts.

{% include "schema_rules.tpl" %}
