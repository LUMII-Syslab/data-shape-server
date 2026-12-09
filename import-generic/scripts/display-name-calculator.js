const { db, DRY_RUN } = require('../config')

async function requireDisplayNameProcedure(dbSchema = process.env.DB_SCHEMA) {
  if (DRY_RUN) return

  const { installed } = await db.one(`
    select to_regprocedure(format('%I.calculate_display_names(boolean)', $1)) is not null as installed
  `, [dbSchema])
  if (!installed) {
    throw new Error(`Install calculate_display_names in schema "${dbSchema}" using db-templates/patches/patch-003-calculate-display-names.pgsql.`)
  }
}

async function calculateDisplayNames(dbSchema = process.env.DB_SCHEMA) {
  if (DRY_RUN) {
    console.log('running in dry mode')
    return 'done'
  }

  const languages = (process.env.ANNOT_LANG_PRIORITIES ?? '').split(',')
    .map(language => language.trim().toLowerCase()).filter(Boolean)
  if (!languages.includes('en')) languages.push('en')

  await db.tx(async transaction => {
    await transaction.one("select set_config('dss.annot_lang_priorities', $1, true)", [languages.join(',')])
    await transaction.none('call $1:name.calculate_display_names()', [dbSchema])
  })
  return 'done'
}

if (!module.parent) {
  requireDisplayNameProcedure()
    .then(() => calculateDisplayNames())
    .then(console.log)
    .catch(error => {
      console.error(error)
      process.exitCode = 1
    })
}

module.exports = {
  calculateDisplayNames,
  requireDisplayNameProcedure,
}
