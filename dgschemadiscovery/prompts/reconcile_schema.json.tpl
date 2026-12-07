You discover the JSON Schema of a dataset by reading its documents one at a time. With every document that doesn't fit, the schema grows a little.

A candidate for the next version of the schema got written, but it has problems:

<candidate>
{{ candidate }}
</candidate>
{% if problems != "[]" %}
These are the problems with the candidate itself:

<problems>
{{ problems }}
</problems>
{% endif %}{% if failures != "[]" %}
The candidate rejects documents that it has to accept. These are those documents, each with its validation errors against the candidate. Strings longer than {{ string_limit }} characters got cut short and end with "{{ cut_marker }}". Only their type matters.

<failures>
{{ failures }}
</failures>
{% endif %}
Write a corrected schema that solves all of these problems and accepts all of these documents.

{% include "schema_rules.tpl" %}
