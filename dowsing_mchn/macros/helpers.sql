{#
    Showdown/Smogon ID: lowercase letters and digits only.
    "Great Tusk" -> "greattusk", "great-tusk" -> "greattusk", "Choice Scarf" -> "choicescarf".
    Applying it to both sources gives them a shared join key.
#}
{% macro to_showdown_id(column) -%}
    regexp_replace(lower({{ column }}), '[^a-z0-9]', '', 'g')
{%- endmacro %}


{#
    PokeAPI links related records by URL: "https://pokeapi.co/api/v2/generation/9/" -> 9.
#}
{% macro id_from_url(column) -%}
    cast(regexp_extract({{ column }}, '/(\d+)/?$', 1) as integer)
{%- endmacro %}
