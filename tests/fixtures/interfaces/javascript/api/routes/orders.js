const express = require("express");

const router = express.Router();

router.get("/:id", (req, res) => res.send("order"));
router.post("/", (req, res) => res.send("created"));

module.exports = router;
