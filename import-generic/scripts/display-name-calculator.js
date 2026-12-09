const debug = require('debug')('display-name')
const col = require('ansi-colors')
const _ = require('lodash')
const ProgressBar = require('progress')

const c = require('../config');
const { DB_CONFIG, db, DRY_RUN } = c

// let LL = [ 'en', 'de', 'lv' ]
let LL = (process.env.ANNOT_LANG_PRIORITIES ?? '').split(',').map(x => x.trim().toLowerCase()).filter(x => !!x)
if (!LL.includes('en')) LL.push('en')

console.log('effective annot language order:', LL)

/*
    annot_types (id, iri, ns_id, local_name
    class_annots (id, class_id, type_id, annotatio::text, language_code)
    classes (id, iri, ..., local_name, display_name, ...)
    property_annots
    properties

Shēmas pēcapstrāde ielasīšanā / pēc ielasīšanas
Divi darbi:
Saturīgu namespace prefix piedāvāšana (šobrīd neatrastos apzīmē ar n1, n2, ..)
Lasāmu vārdu pievienošana klasēm un propertijām

p.2 ir vienkāršāks:
Skriptam var tikt padota (config failā ierakstīta) valodu secība, piemēram: lv,en,de . Ja secība tukša, vai tajā nav iekšā en, en tiek pierakstīts secības galā. Sākumā valodu saraksta parametru neapskatām un pieņemam, ka tas ir vienkārši ‘en’.

Ja klases vai propertijas local_name=display_name un šis display_name ir mnemonisks, tad display_name pārveido šādā formā:
[<label_fragment> (<local_name>)]

Šeit <label_fragment> tiek iegūts no tabulas class_annots vai property_annots atbilstošajiem rakstiem, skatoties šādas anotācijas:
rdfs:label -> skos:prefLabel -> skos:altLabel -> cita anotācija pirmajā saraksta valodā
rdfs:label -> skos:prefLabel -> skos:altLabel -> cita anotācija otrajā saraksta valodā
…
rdfs:label -> skos:prefLabel -> skos:altLabel -> cita anotācija bez valodas
Iegūtā anotācija tiek īsināta līdz 50 simboliem (ja tā ir garāka, tad atstāj pirmos 48 un pieliek ‘..’)

Ko nozīmē mnemonisks nosaukums: skatāmies atsevišķi teksta daļu un ciparu daļu. Nosaukums ir mnemonisks, ja izpildās viens no šiem nosacījumiem (pagaidām viens, varbūt, ka kādi piemēri liks ieviest vēl kādu):
Rakstu skaits tabulā, kam ir šī teksta daļa, ir lielāks par teksta daļas garumu, vai

Papildus vēl klāt: ja anotācija neatrodas, tad display_name paliek tāds, kāds bija.

 */

const langPrio = a => {
  let pos = LL.indexOf(a.language_code)
  return pos >= 0 ? pos : 99
}

const annotTypePrio = a => {
  if (a.type_id === 1) return 1
  else if (a.type_id === 3) return 3
  else if (a.type_id === 4) return 4
  else return 99
}

// Capitals touching another capital or a digit are part of the identifier code.
const alphabeticParts = name => name
  .split(/(?:[^\p{L}_ -]|\p{Lu}(?=[\p{Lu}\p{Nd}])|(?<=[\p{Lu}\p{Nd}])\p{Lu})+/u)
  .map(part => part.replace(/^[_ -]+|[_ -]+$/g, ''))
  .filter(Boolean)

const nameIsTechnical = async (row, baseTable, dbSchema, partCounts) => {
  let dn = row.display_name
  let tailPos = dn.search(/_?\d+/)
  if (tailPos === -1) return false
  if (alphabeticParts(row.local_name).some(part => {
    const length = Array.from(part).length
    return length >= 3 && length >= (partCounts.get(part) ?? 0)
  })) return false

  let head = dn.slice(0, tailPos)
  let similarCount = (await db.any(`select count(*)
        from $2:name.${baseTable}
        where display_name like $1`, [`${head}%`, dbSchema])
  )[0].count

  return Number.parseInt(similarCount, 10) > tailPos
}

const PARAMS = [
  ['classes', 'class_annots', 'class_id'],
  ['properties', 'property_annots', 'property_id'],
]

async function calculateDisplayNames(dbSchema = process.env.DB_SCHEMA) {
  if (DRY_RUN) console.log('running in dry mode')

  const partCounts = new Map()
  for (const { local_name } of await db.any(`
      select local_name from $1:name.classes where local_name is not null
      union all
      select local_name from $1:name.properties where local_name is not null
  `, [dbSchema])) {
    for (const part of alphabeticParts(local_name)) {
      partCounts.set(part, (partCounts.get(part) ?? 0) + 1)
    }
  }

  for (const [baseTable, annotTable, fkColumn] of PARAMS) {
    const rows = await db.any(`
            select * from $1:name.${baseTable}
            where display_name = local_name;`, [dbSchema]);

    console.log(`${rows.length} rename candidates in ${dbSchema}.${baseTable}`)

    const bar = new ProgressBar(`${baseTable} :bar (:current of :total)`, { total: rows.length, width: 100 })

    for (const row of rows) {
      bar.tick()

      let isTechnical = await nameIsTechnical(row, baseTable, dbSchema, partCounts)
      if (!isTechnical) continue

      // vajag jaunu d_n
      let annotations = await db.any(`select type_id, language_code, annotation
                from $2:name.${annotTable}
                -- join annot_types t on a.type_id = t.id
                where ${fkColumn} = $1`, [row.id, dbSchema])

      // console.log(`${annotations.length} annotations found for ${baseTable} ${row.display_name}`)

      if (annotations.length === 0) continue

      let sortedAnnotations = _.sortBy(annotations, [langPrio, annotTypePrio])

      let bestAnnot = sortedAnnotations[0].annotation

      if (bestAnnot === row.local_name) {
        // annot the same as local_name => don't change
        continue
      }

      if (bestAnnot.length > 50) bestAnnot = bestAnnot.slice(0, 48) + '..'

      let newDisplayName = `[${bestAnnot} (${row.local_name})]`
      if (!DRY_RUN) {
        await db.none(`update $3:name.${baseTable}
                    set display_name = $2
                    where id = $1`, [row.id, newDisplayName, dbSchema])
      }
      // console.log(`new d_n in ${baseTable} is ${newDisplayName}`)
    }
  }

  return 'done'
}

if (!module.parent) {
  calculateDisplayNames().then(console.log).catch(console.error)
}

module.exports = {
  calculateDisplayNames,
}

