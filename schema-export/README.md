# DSS Knowledge Graph

DSS Knowledge graph exposes [Data Shape Server](https://github.com/LUMII-Syslab/data-shape-server) database information about the schemas of Knowledge graphs in a form of a knowledge graph itself.

The [ontology](./ontology) folder provides the KG structure description both in OWL and SHACL formats. The actual DSS content export into the KG format is governed by [mapping_data.csv](./mapping_data.csv) (the data part) and [mapping_ontology.csv](./mapping_ontology.csv) (the ontology part) mappings that are run by the [rdf_triple_pipeline.py](./rdf_triple_pipeline.py) process, as described below.

## SPARQL Endpoint Schema Knowlede Graph

A resource of the schemas of existing SPARQL endpoints, both in the form of a knowledge graph and in the form of DSS database dumps, is available as a repository [Data Schemas for Public SPARQL Endpoints](https://doi.org/10.5281/zenodo.25378487) on Zenodo and can be queried online at https://qlever.semtech.lv/schemas .
Its creation is described in the [resource_2027](./resource_2027) folder.

Choosing the DSS schema `s27_https_qlever_semtech_lv_api_schemas` in [ViziQuer Playground](https://viziquer.app) allows creating visual schema diagram of the schema KG, as well as visual queries over the KG data. Choosing a schema of a particular endpoint shall allow creating visual diagrams of its schema (or schema fragment; the size of the diagram is to be considered).

## KG Creation Process

`run_onto_sample.bat` creates the triples for the ontology. For the sake of the uniformity of the process in different modes, 
specify at least one schema existing in the database.

`run_single_sample.bat` creates the triples for a single schema from the dataset. The schema name need to correspond to an actual name of the schema name in the database that is of the structure expected by `mapping_data.csv`.

`run_batch_sample.bat` creates the triples for all schemas with names in the specified `.csv` file (`schemas_sample.csv` in the example). The schema names need to correspond to the actual names of schemas in the database that are of the structure expected by `mapping_data.csv`.

Adjust the parameters before running the process.

To export the DB data in accordance with another vocabulary, adjust the mapping files.


## Acknowledgements

This work has been supported in part by Latvian Science Council project lzp-2024/1-0665 "What is in your Knowledge Graph", implemented at [Institute of Mathematics and Computer Science, University of Latvia](https://lumii.lv).
