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


{#
    A distinct name for a Pokémon seen in Smogon's data. PokeAPI names are unique except
    where several Smogon forms map to one PokeAPI Pokémon (all 17 Arceus types -> 'arceus'):
    those get the form from the Showdown ID ('arceus' + 'arceusfire' -> 'arceus-fire').
#}
{% macro smogon_form_name(pokemon_name, smogon_id) -%}
    case
        when {{ smogon_id }} != {{ to_showdown_id(pokemon_name) }}
         and starts_with({{ smogon_id }}, {{ to_showdown_id(pokemon_name) }})
        then {{ pokemon_name }} || '-' || substr({{ smogon_id }}, length({{ to_showdown_id(pokemon_name) }}) + 1)
        else {{ pokemon_name }}
    end
{%- endmacro %}
