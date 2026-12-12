const express = require("express");
const orders = require("./routes/orders");

const app = express();
app.use("/orders", orders);

app.get("/status", (req, res) => res.send("ok"));

module.exports = app;
